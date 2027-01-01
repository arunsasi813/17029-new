import argparse, json, logging, os, re, shutil, sqlite3, sys, time
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, Timer, local
from time import perf_counter
from uuid import uuid4
import engine
import layouts
import look as naming
import related
import ticket360
import short_over
import split, bulk_split, receivables, reopen, notes, open_checks, manual_month, view360, people, solutions, wildcard
import ccd_diff
import entry_ops
import register_values
import generation as gen
import pool
import opening_workbook as ow
import offsets
import tickets
import reports
import workspace
import opening_control as oc
import report_builder as rb
import loaded
import lookup
import intake, manual_items, operations, close_tools, input_review
import archive
import coord, coord_ops, shared_root, branding
import erase, originals, reco_check, restore, sides, dashboard, impact, jobs, computations, opening_parts, prepared, closing_day, reco_month, month_lines, movement, report_logo, more_notes
import appearance, emd, overview, rates, registers, report_style, storage, uploads
import datastore
import features
import reco_steps
import service, stopping, updates, version
import year_ops, years
from collections import deque
from contextlib import closing, nullcontext

def valid_size(width,height):
    if type(width) is int and type(height) is int and 420<=width<=7680 and 360<=height<=4320:
        return width,height
    return None


# How the app looks on this PC: preference -> (default, allowed values).
LOOK={'theme':('system',{'system',*appearance.THEMES}),'shape':('soft',set(appearance.SHAPES)),'motion':('rise',set(appearance.MOTIONS)),'dash_kind':('glance',dashboard.SLIDES),'dash_move':('moved',{'moved','closing'}),'dash_style':('chart',{'chart','table','tiles','both'}),'dash_by':('doc',{'doc','line'}),'dash_group':('review',{'review','remark'}),'manual_columns':('period|doc|tag|branch|remarks|ccy|fc|aed',operations.Shown()),
      'dash_show':('aed',{'aed','n','both'}),'dash_cards':('1',{'0','1'}),'dash_hide':('',dashboard.Hidden()),'dash_young':('split',set(dashboard.YOUNG)),'dash_asat':('month',{'month','today'}),'home_chart':('columns',{'columns','line','bars','table'}),'dash_off':('',dashboard.Hidden(True)),'dash_age_style':('table',{'table','chart'}),'dash_pct':('10',impact.Percent()),'dash_pcts':('',impact.Percent(True)),'dash_linked':('0',{'0','1'}),'dash_emdpaid':('0',{'0','1'}),'reco_once':('all',set(offsets.AT_ONCE)),'reco_others':('1',{'0','1'}),'reco_mode':('exchange',{'exchange','no-line'}),'gen_rates':('differ',set(rates.WAYS)),'gen_interim':('0',{'0','1'}),'gen_part':('0',{'0','1'}),'dash_pick':('all',{'all','debit','credit'}),'rail':('0',{'0','1'}),
      'effects':('on',{'on','off'}),'report_style':(report_style.DEFAULT,set(report_style.STYLES)),'document_numbers':('documents',set(report_style.NUMBERS))}


def read_preferences(path):
    try: data=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError): data={}
    if not isinstance(data,dict): data={}
    w,h=valid_size(data.get('width'),data.get('height')) or (1180,780)
    size=data.get('page_size')
    if isinstance(data.get('theme'),str):data['theme']=appearance.GONE.get(data['theme'],data['theme'])
    look={k:data[k] if isinstance(data.get(k),str) and data[k] in allowed else default for k,(default,allowed) in LOOK.items()}
    return dict(width=w,height=h,page_size=size if type(size) is int and size in (10,25,50,100) else 25,**look)


def _save_types(name):
    """What the save dialog offers for a file name: its own type, and any file for one that was uploaded."""
    ext=Path(name).suffix.lower()
    known={'.zip':'ZIP archives (*.zip)','.pdf':'PDF documents (*.pdf)','':'Excel workbooks (*.xlsx)','.xlsx':'Excel workbooks (*.xlsx)'}
    return (known[ext],) if ext in known else ((f'{ext[1:].upper()} files (*{ext})',) if ext[1:].isalnum() else ())+('All files (*.*)',)


class Bridge:
    REST=4  # seconds
    _html=''  # the page, once it was put together (main())

    def __init__(self, data, profile=None, lock_folder=None, lock_source='data folder', shared_profile=None, defer=False, top=None, args=()):
        # data: the folder of this workspace, or on a shared one this PC's copy of the year that is worked in. top: then the shared folder with its years.
        self._actor=workspace.account();self._profile=profile;self._selected_folder=None
        data.mkdir(parents=True,exist_ok=True)
        self._tl=local(); self._top=Path(top or data); self._sharing_now=None; self._years_kept=[]; self._years_seen=0
        self._home=data if top else years.current(data)
        self._window=None; self._files={}; self._jobs={}; self._facts={}; self._past=deque(maxlen=60); self._run=None; self._steps={}; self._resting=None; self._engines=datastore.engines(); self._lock=Lock()
        if not top: year_ops.link(self)
        if not defer: self._open()
        self._prefs_path=data/'display-preferences.json'; self._prefs_lock=Lock()
        self._prefs=read_preferences(self._prefs_path); report_style.use(self._prefs['report_style']); report_style.numbers(self._prefs['document_numbers']); report_style.logo_from(lambda:report_logo.current(self._home))
        self._lanes={}; self._pool=self._lane('light')  # jobs.py says which job goes where
        # Write locks and presence heartbeat; see coord.py and coord_ops.py.
        root=Path(lock_folder) if lock_folder else data/'coord'
        self._coord=coord.Coordinator(root,self._actor); self._shared_profile=shared_profile
        self._coord_where=dict(path=str(root),source=lock_source,network=shared_root.is_network(root)); self._coord.version=version.current()
        self._desk=service.Desk(self,args)  # maintenance and new versions
        self._reco_later=self._reco_passed=frozenset()
        self._ahead=prepared.Worker(self)  # Document 360 in advance: does nothing unless it is switched on

    @property
    def _data(self):
        """The folder of the year this request is about: the one that is worked in, or a closed one the page shows (year_ops.py)."""
        return getattr(self._tl,'home',None) or self._home

    @property
    def _sharing(self):
        home=getattr(self._tl,'home',None)
        return datastore.sharing(home) if home else self._sharing_now

    def _known_years(self):
        """The list of the years, read again after some seconds: another PC may close one."""
        if self._desk.watch.away: return self._years_kept  # disconnected (maintenance.py)
        if time.monotonic()-self._years_seen>=year_ops.WATCH or not self._years_seen:
            try:self._years_kept=years.read(self._top)
            except OSError:pass  # the shared folder is away: what was known stays
            self._years_seen=time.monotonic()
        return self._years_kept

    def _open(self):
        """Open (and on first use set up) the workspace's access list. Deferred while a shared copy downloads."""
        with closing(workspace.connect(self._data,self._actor)):pass
        people.load(self._data); coord.shown=people.show

    def _share(self, sharing):
        """Work on a shared workspace: saves go through sharing (replica.Sharing), which also catches up in the background."""
        self._sharing_now=sharing; sharing.coordinator=self._coord; self._years_seen=0; year_ops.link(self); sharing.start()

    def _lane(self, name):
        if name not in self._lanes: self._lanes[name]=ThreadPoolExecutor(max_workers=1,thread_name_prefix=name)
        return self._lanes[name]

    def _busy(self, but=()):
        """The facts of the jobs that run. but: lanes that do not count."""
        return [self._facts[i] for i,j in self._jobs.items() if not j.done() and self._facts[i]['lane'] not in but]

    def _others_busy(self):
        """Whether a job other than the one of this thread runs."""
        with self._lock: return any(not j.done() for i,j in self._jobs.items() if i!=getattr(self._tl,'job',None))

    def _shrink(self):
        """While the window is open: give back what the closed lines of a month took in the databases. Not worth a message when it cannot."""
        import compact, inputs as line_files
        try: compact.shrink(self._home); line_files.tidy(self._home)
        except Exception: logging.info('The databases were not compacted; next time.',exc_info=True)

    def _rest(self, much=False):
        """After a job, a slow call or one that read lines from files: once nothing more came for some seconds, give the memory back."""
        with self._lock:
            if self._engines==datastore.engines() and not much: return
            self._engines=datastore.engines()
            if self._resting: self._resting.cancel()
            self._resting=Timer(self.REST,self._rested); self._resting.daemon=True; self._resting.start()

    def _rested(self):
        with self._lock: busy=any(not j.done() for j in self._jobs.values())
        if not busy: datastore.give_back()  # else after the job that runs now

    def _close(self):
        if self._resting: self._resting.cancel()
        self._ahead.stop()
        if self._sharing_now: self._sharing_now.stop()
        if self._run: self._run.stop=True
        self._coord.stop()
        for lane in self._lanes.values(): lane.shutdown(cancel_futures=True)

    def _write_preferences(self, **changes):
        with self._prefs_lock:
            value=self._prefs|changes
            if value==self._prefs and self._prefs_path.exists(): return
            self._prefs_path.parent.mkdir(parents=True,exist_ok=True)
            tmp=None
            try:
                with NamedTemporaryFile(mode='w',encoding='utf-8',dir=self._prefs_path.parent,delete=False) as f:
                    tmp=Path(f.name); json.dump(value,f)
                os.replace(tmp,self._prefs_path)
                self._prefs=value
            finally:
                if tmp: tmp.unlink(missing_ok=True)

    def _save_size_on_close(self):
        try:
            size=valid_size(self._window.width,self._window.height)
            if size: self._write_preferences(width=size[0],height=size[1])
        except Exception:
            logging.exception('Could not save window size')

    def _guard(self, fn, *args):
        try: return {'ok':True,'value':fn(*args)}
        except (ValueError, UnicodeError) as e: return {'ok':False,'error':str(e)}
        except sqlite3.IntegrityError as e:
            if ' is closed. Nothing can be changed' in str(e): return {'ok':False,'error':str(e)}  # the triggers of a closed year (years.guard)
            logging.exception('Desktop operation failed'); return {'ok':False,'error':'Could not complete this operation. Check the files and desktop.log.'}
        except Exception as e:
            logging.exception('Desktop operation failed')
            return {'ok':False,'error':datastore.full(e) or 'Could not complete this operation. Check the files and desktop.log.'}

    def _dialog(self, save=False, slot=None, filename=None, multiple=False):
        import webview
        filters={
            'Short / Over':('CSV extracts (*.csv)',),
            **dict.fromkeys(('Notes list','Split list'),('Lists (*.xlsx;*.xlsm;*.csv;*.txt)',)),
            'Manual month':('Filled template (*.xlsx)',),
            'Balances':('OF balances (*.xlsx;*.xlsm;*.csv;*.txt)',),
            'Closing lines':('Filled template (*.xlsx)',), 'Documents of an opening':('Filled template (*.xlsx;*.csv)',),
            'Opening pool':('Opening pool files (*.xlsx;*.csv)',),
            'Receivables breakup':('Receivables workbook (*.xlsx)',),'Manual invoices':('Manual invoice file (*.xlsx;*.xlsm)',),
            'CCD':('CCD4009 files (*.dlt)',),
            'OF':('OF data files (*.tsv;*.txt)',),
            'SLP':('SLP3209 text files (*.txt;*.dlt)',),
            'Exchange IT':('Excel workbooks (*.xlsx)',),
            'Backup':('Workspace backups (*.zip)',),'New version':('Program (*.exe)',),'Logo':('Pictures (*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp;*.svg)',),
            'Lookup list':('Lists (*.xlsx;*.xlsm;*.csv;*.txt)',),'Attachment':('All files (*.*)',),
            **{role:(text,) for role,(text,_) in uploads.ROLES.items()},
            uploads.ANY:(uploads.ANY_FILES,),
        }
        values=self._window.create_file_dialog(webview.SAVE_DIALOG if save else webview.OPEN_DIALOG,
              save_filename=(filename or '17029_Exception_Run.xlsx') if save else '',
              file_types=_save_types(filename or '') if save else filters[slot], allow_multiple=multiple)
        if multiple:return [Path(x) for x in ([values] if isinstance(values,str) else values or ())]
        return Path(values if isinstance(values,str) else values[0]) if values else None

    def pick(self, slot):
        def do():
            perms=workspace.permissions(self._data,self._actor)
            if slot=='Receivables breakup':workspace.authorize(perms,'notes-file',{},'ar-clear')  # its subnominals are checked when it runs
            elif slot=='Opening pool':workspace.authorize(perms,'opening-preview',{})
            else:workspace.authorize(perms,'upload',{})
            if slot not in (*engine.SPECS,*gen.AUX,'Opening pool','Receivables breakup'): raise ValueError('Invalid source role.')
            path=self._dialog(slot=slot,multiple=slot in (*engine.SPECS,*gen.AUX))
            if path:
                with self._lock: self._files[slot]=path
                return ", ".join(x.name for x in path) if isinstance(path,list) else path.name
        return self._guard(do)

    def _start(self, fn, *args):
        with self._lock:
            op=getattr(self._tl,'op','') or ''; lane=jobs.room(op,self._busy())
            for old in [i for i,j in self._jobs.items() if j.done()][:max(0,len(self._jobs)-9)]: self._jobs.pop(old); self._facts.pop(old,None)
            if self._sharing and not getattr(fn,'saves_itself',False):
                # A background job runs on the latest shared data and keeps other PCs' saves back once it saves.
                fn=self._shared_job(fn,getattr(self._tl,'op','') or 'job')
            ident=uuid4().hex; token=stopping.Token(); bound=coord_ops.bind(self,fn); side=sides.now(),sides.part(); home=getattr(self._tl,'home',None)
            def job(*args):
                self._tl.job=ident; self._tl.home=home; sides.use(*side)
                try:
                    with self._ahead.hold() if op in jobs.ALONE else nullcontext(): return jobs.run(token,bound,*args)
                finally: self._tl.job=None; self._tl.home=None; self._steps.pop(ident,None); self._rest(True)
            page,tab=getattr(self._tl,'came','').partition(' ')[::2]
            self._facts[ident]=dict(op=op,lane=lane,page=page,tab=tab or side[0] or 'dash',at=time.time(),seen=False,token=token)
            fact=self._facts[ident]; self._jobs[ident]=self._lane(lane).submit(job,*args)
        self._jobs[ident].add_done_callback(lambda done:self._ended(ident,fact,done))
        return {'id':ident}

    def _ended(self,ident,fact,job):
        """Keep what a finished job was, for the screen Jobs."""
        try: state,text=jobs.ended(fact,job)
        except Exception: state,text='done',''  # a result it has no words for
        self._past.append(dict(id=ident,name=jobs.called(fact['op']),page=fact['page'],tab=fact['tab'],at=fact['at'],seconds=round(time.time()-fact['at'],1),state=state,text=text))

    def _stop_job(self,ident):
        """Ask a running job of this window to stop. Returns what the screen Jobs shows."""
        with self._lock:
            fact,job=self._facts.get(ident),self._jobs.get(ident)
            if fact and job and not job.done():
                if fact['op'] in jobs.FIRM: raise ValueError(f"{jobs.called(fact['op'])} cannot be stopped half way. Wait until it has finished.")
                if fact['op']==jobs.COMPUTE and self._run: self._run.stop=True
                fact['token'].stop()
            return jobs.everything(self._facts,self._jobs,self._steps,self._past)

    def _say(self, text):
        """What the running job is doing; the page shows it while it waits."""
        stopping.check()
        ident=getattr(self._tl,'job',None)
        if ident: self._steps[ident]=text

    def _files_pick(self,role):
        """Let the user pick files and list them, each with the month its name or content suggests."""
        if role not in (*uploads.ROLES,uploads.ANY): raise ValueError('Choose a listed file type.')
        paths=self._dialog(slot=role,multiple=True)
        if not paths: return None
        def look():
            out=[]; kept={}
            for i,path in enumerate(paths,1):
                self._say(f'Reading {i} of {len(paths)}: {path.name}')
                ident=uuid4().hex[:12]; kept[ident]=path
                out.append(dict(uploads.look_any(self._data,path) if role==uploads.ANY else uploads.look(self._data,role,path),id=ident))
            with self._lock: self._files['files '+role]=kept
            return dict(role=role,files=uploads.same_month(out) if role==uploads.ANY else out)
        return self._start(look)

    def _files_load(self,q):
        role=q.get('role'); items=json.loads(q.get('items','[]'))
        if role not in (*uploads.ROLES,uploads.ANY) or not isinstance(items,list) or not items: raise ValueError('Pick the files first.')
        with self._lock: kept=self._files.get('files '+role) or {}
        if any(not isinstance(x,dict) or x.get('id') not in kept for x in items): raise ValueError('The list of files changed. Pick the files again.')
        todo=[]
        for x in items:
            kind=role if role!=uploads.ANY else x.get('role'); period=str(x.get('period') or '')
            if kind not in (*uploads.ROLES,*uploads.recognise.SOURCES): raise ValueError(f'Choose what {kept[x["id"]].name} is.')
            for month in period.split(',') if period else (): engine.period_key(month)
            todo.append(dict(role=kind,path=kept[x['id']],period=period,subs=str(x.get('subs') or ''),kind=x['kind'] if (kind,x.get('kind')) in (('SLP','interim'),('CCD','interim'),('CCD',ccd_diff.KIND)) else 'official',
                             columns=x.get('columns') if isinstance(x.get('columns'),dict) else None))
        return self._start(self._load_files,todo)

    def _load_files(self,todo):
        save=self._sharing.run if self._sharing else (lambda label,fn:fn())
        return uploads.load_all(self._data,todo,self._actor,save,self._say)
    _load_files.saves_itself=True  # each file is a save of its own

    def _shared_job(self, fn, label):
        sharing=self._sharing
        def job(*args): return sharing.run(label,lambda:fn(*args),long=True)
        return job

    @staticmethod
    def _xlsx_path(path,add=True):
        if add and not path.suffix:path=path.with_suffix('.xlsx')
        if path.suffix.lower()!='.xlsx':raise ValueError('Use an .xlsx workbook.')
        return path

    def _preview_amend(self,path):
        result=oc.amend(self._data,path,self._actor)
        with self._lock:self._files['opening amendment']=(path,result.pop('sha'),result.get('sub',''))
        return dict(result,filename=path.name)

    def _preview_opening(self,path):
        result=pool.preview_opening(path)
        with self._lock:self._files['Opening pool']=(path,result.pop('sha'))
        return dict(result,filename=path.name)

    @staticmethod
    def _advised(result):
        """A run result with the wording of the solutions its issues offer."""
        return dict(result,fixes=solutions.wording({f for a in result['advice'] for f in a['fixes']}))

    def _drop_backup(self):
        with self._lock:kept=self._files.pop('backup',None)
        if kept:kept['work'].cleanup()

    def read_list(self,path,sheet):
        """lookup.read_file() of a copy on this PC, so that what is kept with the uploaded files is what was read."""
        with self._lock:
            if not hasattr(self,'_lists'):self._lists=datastore.own_folder('lists')
        copy=Path(self._lists.name)/uuid4().hex/path.name
        copy.parent.mkdir();shutil.copyfile(path,copy)
        return dict(lookup.read_file(copy,sheet),path=copy)

    def _notes(self,op,q,perms,allowed):
        if op=='notes-template':
            empty=q.get('empty')=='1'
            if not empty:workspace.require_scope(perms,q.get('sub',''))
            dest=self._dialog(save=True,filename='17029_Comments_Template.xlsx')
            return self._start(reports.export,self._data,'template',q.get('sub',''),q.get('period',''),self._xlsx_path(dest),False,'all',False,q.get('doc',''),empty,q.get('each')=='common') if dest else None
        def keep(data,named=True):
            data['named']=named
            with self._lock:self._files['notes list']=data;self._files.pop('notes check',None)
            return notes.described(data)
        if op=='notes-file':
            path=self._dialog(slot='Notes list')
            return self._start(lambda:keep(self.read_list(path,'Annotations'))) if path else None
        if op=='notes-paste':
            if q.get('cells'):  # written on the screen, for one Common Line ID
                head,*rows=json.loads(q['cells'])
                if not head or len(rows)>100 or any(len(r)!=len(head) or not all(isinstance(v,str) for v in r) for r in rows):raise ValueError('Nothing to check.')
                return keep(dict(name=str(q.get('name') or 'Typed on the screen')[:120],headers=head,rows=rows))
            text=q.get('text','')
            first=text.strip('\r\n').split('\n',1)[0].split('\t')
            named=notes.has_heads(first)
            return keep(lookup.read_text(text,named),named)
        with self._lock:data=self._files.get('notes list');checked=self._files.get('notes check')
        if not data:raise ValueError('Choose the Excel file or paste the cells first.')
        if op=='notes-check':
            spot,mode,by=json.loads(q.get('columns','{}')),q.get('mode','replace'),q.get('by') or 'line'
            def look():
                found=notes.check(self._data,data,spot,mode,allowed,by)
                with self._lock:self._files['notes check']=dict(proof=found['proof'],subs=found['subs'],spot=spot,mode=mode,by=by,new=[t for t,_ in found['new_remarks']])
                return found
            return self._start(look)
        if op=='notes-apply':
            if not checked or checked['proof']!=q.get('proof'):raise ValueError('Check the list first.')
            return self._start(notes.apply,self._data,data,checked['spot'],checked['mode'],checked['proof'],allowed,checked['by'])
        raise ValueError('Unknown operation.')

    def _splits(self,op,q,perms,allowed):
        if op=='split-template':
            if q.get('empty')!='1':workspace.require_scope(perms,q.get('sub',''))
            dest=self._dialog(save=True,filename='17029_Split_Template.xlsx')
            return self._start(bulk_split.template,self._data,self._xlsx_path(dest),q) if dest else None
        if op=='split-back':return self._start(bulk_split.back,self._data,q.get('id',''),q.get('reason',''),self._actor,allowed)
        def keep(data):
            data['named']=True;bulk_split.columns(data['headers'])  # says what is missing
            with self._lock:self._files['split list']=data;self._files.pop('split check',None)
            return dict(name=data['name'],rows=len(data['rows']))
        if op=='split-file':
            path=self._dialog(slot='Split list')
            return self._start(lambda:keep(self.read_list(path,bulk_split.SHEET))) if path else None
        if op=='split-paste':
            text=q.get('text','')
            if not bulk_split.has_heads(text.strip('\r\n').split('\n',1)[0].split('\t')):raise ValueError('Copy the cells together with their headings (Line ID, Part AED, …).')
            return keep(lookup.read_text(text,True))
        with self._lock:data=self._files.get('split list');checked=self._files.get('split check')
        if not data:raise ValueError('Choose the filled template or paste its cells first.')
        if op=='split-check':
            rest=q.get('keep')=='1'
            def look():
                found=bulk_split.check(self._data,data,rest,allowed)
                with self._lock:self._files['split check']=dict(proof=found['proof'],subs=found['subs'],keep=rest)
                return dict(found,name=data['name'])
            return self._start(look)
        if op=='split-apply':
            if not checked or checked['proof']!=q.get('proof'):raise ValueError('Check the list first.')
            return self._start(bulk_split.apply,self._data,data,checked['keep'],checked['proof'],q.get('reason',''),self._actor,allowed,self._say)
        raise ValueError('Unknown operation.')

    def _review(self,op,q):
        """The Input File Review. The lines it reads stay in a folder on this PC until the app closes, so that a changed formula takes a moment."""
        if op=='input-review-files':return input_review.catalog(self._data)
        if op=='input-review-changes':return input_review.history(self._data)
        if op=='input-review-save':return self._start(input_review.save,self._data,q,self._actor)
        if op=='input-review-change':return self._start(input_review.change,self._data,q.get('key',''),q.get('what',''),self._actor)
        with self._lock:
            if not hasattr(self,'_review_dir'):self._review_dir=datastore.own_folder('review')
        desk=input_review.Desk(self._review_dir.name)
        if op=='input-review-setup':return input_review.setup(self._data,desk)
        if op=='input-review-check':return dict(problems=input_review.problems(self._data,q,desk))
        if op=='input-review-values':return input_review.values(self._data,desk,q)
        if op=='input-review-run':
            tried=json.loads(q['only']) if q.get('only') else None  # one comparison as it is typed, not saved
            if tried is not None and not isinstance(tried,dict):raise ValueError('Invalid request.')
            return self._start(lambda:input_review.run(self._data,desk,q,input_review.checks(self._data) if tried is None else [input_review.typed(tried)],self._say,tried is not None))
        if op=='input-review-detail':return input_review.detail(desk,q)
        if op=='input-review-export':
            input_review.known(desk,q.get('review'))
            dest=self._dialog(save=True,filename='17029_Input_File_Review.xlsx')
            if not dest:return None
            dest=self._xlsx_path(dest)
            if dest.resolve().is_relative_to(self._data.resolve()):raise ValueError('Save outside the live workspace.')
            return self._start(input_review.export,desk,q['review'],dest)
        raise ValueError('Unknown operation.')

    def _kept_lines(self):
        """A folder on this PC for the lines of the CCD file compared last, until the app closes."""
        with self._lock:
            if not hasattr(self,'_ccd_lines'):self._ccd_lines=datastore.own_folder('ccd')
            return self._ccd_lines.name

    def _ccd_diff(self,op,q):
        if op=='ccd-diff-list':return ccd_diff.listing(self._data,q.get('month',''))
        if op=='ccd-diff-pick':
            month,run=engine.period_key(q.get('month','')),q.get('run','')
            path=self._dialog(slot='CCD')
            if not path:return None
            def compare():
                with self._lock:self._files.pop('ccd difference',None)
                found=ccd_diff.check(self._data,month,path,run,self._say,self._kept_lines())
                with self._lock:self._files['ccd difference']=dict(path=path,month=month,run=run,proof=found['proof'])
                return found
            return self._start(compare)
        with self._lock:kept=self._files.get('ccd difference')
        if op=='ccd-diff-export':
            if not q.get('id') and not kept:raise ValueError('Compare a CCD file first.')
            dest=self._dialog(save=True,filename=f"17029_CCD_Difference_{'file_'+q['id'] if q.get('id') else kept['month']}.xlsx")
            if not dest:return None
            if q.get('id'):return self._start(ccd_diff.export,self._data,self._xlsx_path(dest),q['id'])
            return self._start(ccd_diff.export,self._data,self._xlsx_path(dest),None,kept['month'],kept['path'],kept['run'],self._say,self._kept_lines())
        if op=='ccd-diff-load':
            if not kept or kept['proof']!=q.get('proof'):raise ValueError('Compare the CCD file first.')
            def add():
                done=ccd_diff.load(self._data,kept['month'],kept['path'],self._actor,q.get('reason',''),q.get('gone')=='1',kept['proof'],self._say,self._kept_lines())
                with self._lock:self._files.pop('ccd difference',None)
                return dict(done,text=ccd_diff.wording(done))
            return self._start(add)
        raise ValueError('Unknown operation.')

    def _manual_month(self,op,q,perms):
        if op=='manual-template':
            if q.get('sub','').strip():workspace.require_scope(perms,q['sub'])
            dest=self._dialog(save=True,filename='17029_Exceptions'+''.join('_'+q[k].strip() for k in ('sub','period') if q.get(k,'').strip())+'.xlsx')
            return self._start(manual_month.template,self._data,self._xlsx_path(dest),q.get('sub',''),q.get('period',''),q.get('run','')) if dest else None
        if op=='manual-load':
            with self._lock:self._files.pop('manual month',None)
            manual_month.check_reason(q.get('reason',''))
            path=self._dialog(slot='Manual month')
            if not path:return None
            def read():
                workspace.require_scope(perms,manual_month.scope_of(path)[0])
                found=manual_month.load(self._data,path,q.get('reason',''),people.show(self._actor),self._say)
                if found.get('extra'):
                    with self._lock:self._files['manual month']=dict(path=path,sha=found['sha'],sub=found['sub'],reason=q['reason'])
                    return dict(found,name=path.name)
                return self._advised(found)
            return self._start(read)
        with self._lock:held=self._files.pop('manual month',None)
        if q.get('confirm')!='1' or not held or held['sha']!=q.get('sha'):raise ValueError('Load the workbook and confirm first.')
        workspace.require_scope(perms,held['sub'])
        return self._start(manual_month.add_lines,self._data,held['path'],held['sha'],held['reason'],self._actor)

    def _view360(self,op,q,perms):
        if op=='360-search':
            unknown=wildcard.single(q.get('doc',''));away=q.get('archives')=='1';asked=[x for x in str(q.get('years') or '').split(',') if x]
            shown=years.parse(q['shows']) if q.get('shows') else None
            sections={k for k,part in features.SECTIONS.items() if part in perms['off']};places={k for k,part in features.PLACES.items() if part in perms['off']}
            if not (unknown or away or asked or q.get('files')=='1') and self._data==self._home:
                kept=self._ahead.answer(q.get('doc',''),sections)
                if kept:return dict(self._keep360(kept),prepared=True)
            def look():
                doc=q.get('doc','');older=year_ops.older(self,asked,shown)
                if unknown:
                    found=view360.find(self._data,doc,places,away,older)
                    if found['total']!=1:return found
                    doc=found['matches'][0][0]
                found=view360.collect(self._data,doc,sections,away,older)
                if q.get('files')=='1':found=view360.search_files(self._data,found,self._say)
                return self._keep360(found)
            return self._start(look)
        with self._lock:view=self._files.get('360')
        if not view or view['searched']!=q.get('doc','').strip():raise ValueError('Search the document again first.')
        if op=='360-files':return self._start(lambda:self._keep360(view360.search_files(self._data,view,self._say)))
        name='17029_360_'+''.join(ch if ch.isalnum() else '_' for ch in view['searched'])[:40]
        if op=='360-pdf':
            dest=self._dialog(save=True,filename=name+'.pdf')
            if not dest:return None
            if not dest.suffix:dest=dest.with_suffix('.pdf')
            if dest.suffix.lower()!='.pdf':raise ValueError('Save the report as .pdf.')
            return self._start(view360.report,view,dest,self._actor)
        dest=self._dialog(save=True,filename=name+'.xlsx')
        return self._start(view360.excel,view,self._xlsx_path(dest)) if dest else None

    def _release_job(self,run,scopes,mode,reason):
        """Add months of a draft to the pool one after another, each as a save of its own: what cannot be added does not hold up the others."""
        save=self._sharing.run if self._sharing else (lambda label,fn:fn())
        def work():
            table={(r['sub'],r['period']):r for r in close_tools.release_table(self._data,json.loads((datastore.area(self._data,'exception-runs')/run/'summary.json').read_text(encoding='utf-8')),None,run)} if len(scopes)>1 else {}
            done=[]
            for n,(sub,period) in enumerate(scopes,1):
                self._say(f'Adding {sub} / {period}, {n} of {len(scopes)}')
                how=mode if len(scopes)==1 or table.get((sub,period),{}).get('variance') else 'exact'
                try:done.append([sub,period,True,save('Monthly release',lambda:pool.release(self._data,run,sub,period,None,how,reason))])
                except ValueError as exc:
                    if len(scopes)==1:raise
                    done.append([sub,period,False,str(exc)])
            return done[0][3] if len(scopes)==1 else dict(released=done)
        work.saves_itself=True
        return work

    def _page(self,tab,go=None,year=''):
        """Load the page anew: for a tab, for the lines to open there, for a closed year."""
        if tab not in ('dash','debit','credit'):raise ValueError('Choose Debit or Credit.')
        html=naming.dress(appearance.dress(self._html or appearance.page(),self._prefs,tab,go,year),naming.current(self._home))
        Timer(.15,lambda:self._window.load_html(html)).start()  # after this answer has reached the page that asks
        return None

    def _keep360(self,view):
        with self._lock:self._files['360']=view
        head,rows,money=view360.member_table(view)
        return dict(view,sections=[dict(s,rows=s['rows'][:200]) for s in view['sections']],documents=dict(headers=head,rows=rows,money=money))

    def _upload(self,path,q):
        paths=path if isinstance(path,list) else [path]
        opts={'mode':q.get('scope_mode','all'),'subs':q.get('scope_subs',''),'replace':q.get('replace',''),'override':q.get('override',''),'reason':q.get('reason','')}
        if len(paths)>1 and opts['replace']:raise ValueError('Replace one old file with one new file at a time.')
        _,_,subs=intake.config(q['role'],q['period'],opts)
        if opts['mode']=='include':
            with closing(pool.db(self._data)) as c:
                if any(not operations.enabled(c,sub) for sub in subs):raise ValueError('An included subnominal is inactive.')
        result=[]
        for path in paths:
            try:
                done,said=closing_day.register(self._data,q['role'],q['period'],path,opts,self._actor,q['kind'])
                result.append(dict(done or dict(id='',row_count=0,duplicate=False,ccd_audit=None),name=path.name,said=said))
            except (ValueError,OSError) as exc:result.append(dict(name=path.name,error=datastore.full(exc) or str(exc)))
        if q['role']=='OF' and any('id' in r for r in result):
            import entries
            found=entries.fetch(self._data,self._say)
            if found:result[-1]['entries']=found
        return result


    def _lookup_keep(self,data,path=None):
        with self._lock:self._files['lookup']=dict(data=data,path=path)
        return lookup.preview(data)

    def _lookup(self,op,q,perms):
        if op=='lookup-catalog':return lookup.catalog(features.trim_tables(lookup.SOURCES,perms['off']))
        if op=='lookup-list':return lookup.saved(self._data,self._actor)
        if op=='lookup-save':return lookup.save(self._data,self._actor,q.get('name',''),q['definition'])
        if op=='lookup-delete':return lookup.forget(self._data,self._actor,q.get('name',''))
        if op=='lookup-paste':
            return self._lookup_keep(lookup.read_text(q.get('text',''),q.get('header','1')=='1',q.get('sep','auto')))
        if op=='lookup-file':
            path=self._dialog(slot='Lookup list')
            return self._start(lambda:self._lookup_keep(lookup.read_file(path),path)) if path else None
        with self._lock:kept=self._files.get('lookup')
        if not kept:raise ValueError('Choose a file or paste the values to look up first.')
        if op=='lookup-sheet':
            if not kept['path']:raise ValueError('Pasted values have no sheets.')
            return self._start(lambda:self._lookup_keep(lookup.read_file(kept['path'],q.get('sheet')),kept['path']))
        if op=='lookup-run':return self._start(lookup.run,self._data,kept['data'],q['definition'],None,self._actor)
        if op=='lookup-export':
            dest=self._dialog(save=True,filename='17029_Lookup.xlsx')
            return self._start(lookup.run,self._data,kept['data'],q['definition'],self._xlsx_path(dest),self._actor) if dest else None
        raise ValueError('Unknown operation.')

    def _call(self, op, q):
        side=str((q or {}).get('side') or '')  # the tab of the page: debit, credit, or '' for both (sides.py)
        fy=str((q or {}).get('fy') or '')  # the financial year it shows, '' for the one that is worked in (year_ops.py)
        self._tl.came=str((q or {}).get('from') or '')  # the screen that asks, and its tab: a job is found again there
        sides.use(side,sides.part_of(op))
        try:
            if fy and not year_ops.everywhere(op):
                self._tl.home=year_ops.home_of(self,fy)
                if self._tl.home: year_ops.allowed(op,years.parse(fy))
            return self._asked(op,{**{k:v for k,v in (q or {}).items() if k not in ('side','fy','from')},**({'shows':fy} if fy and op in ('360-search','year-list') else {})})
        finally: sides.use(''); self._tl.home=None

    def _asked(self, op, q):
        home=self._data; self._ahead.look()
        try:perms=workspace.permissions(home,self._actor)
        except (ValueError,sqlite3.Error):
            if self._data==home:raise
            perms=workspace.permissions(self._data,self._actor)  # another year was opened at this moment
        workspace.authorize(perms,op,q)
        writes=op not in workspace.READ or op in SHARED_WRITES
        self._desk.gate(op,writes)
        if op in service.ADMIN or op in service.EVERYONE:
            self._tl.op=op
            try:return service.run(self,op,q)
            finally:self._tl.op=None
        allowed=self._tl.reach=workspace.scope_set(perms)  # reach: also what is in the other tab
        if (sides.now() or sides.part()) and op not in ('job','jobs-now','jobs-all','job-stop','preferences') and not op.startswith(('coord-','settings-')):
            if op not in sides.FREE:
                for sub in [q.get('sub'),*(re.split(r'[\s,;]+',str(q.get('subs') or '')) if op=='generate' else ())]:sides.check(self._data,sub)
            allowed=sides.allowed(self._data,allowed)
        if op.startswith('coord-'):return coord_ops.panel(self,op,q,perms)
        if op not in ('job','jobs-now','jobs-all','preferences','prepared-state'):self._coord.touch();self._ahead.aside()
        body=lambda:self._dispatch(op,q,perms,allowed)
        if self._sharing and writes and op!='settings-status':
            # A save is made on the latest shared data and repeated if another PC saved first.
            plain=body; body=lambda:self._sharing.run(op,plain)
        self._tl.op=op
        try: return coord_ops.run(self,op,q,body)
        finally: self._tl.op=None

    def _dispatch(self, op, q, perms, allowed):
        if op.startswith('year-'):return year_ops.run(self,op,q,lambda fy:self._page(q.get('tab') or 'debit',{'page':q['page']} if q.get('page')=='year' else None,fy))
        if op=='settings-status':
            admin=perms['level']=='admin'
            pending=workspace.configured(self._profile) if admin and self._profile else None
            folder=str(self._data)
            if self._sharing: folder=f'{self._top} (shared workspace; this PC keeps its copy in {self._data})'
            return dict(account=self._actor,level=perms['level'],group=perms['name'],subs=perms['subs'],release=bool(perms['release']),upload=bool(perms['upload']),off=perms['off'],pages=features.pages_off(perms['off']),token=features.token(perms),folder=folder if admin else '',pending=str(pending) if pending and pending!=self._data and not self._sharing else '',can_switch=bool(self._profile) and admin and not self._sharing)
        if op=='settings-users':return workspace.access_list(self._data,self._actor)
        if op in ('settings-folder-pick','settings-folder-save') and self._sharing:
            raise ValueError(f'This PC works on the shared workspace in {self._top}. To use a local data folder again, '
                             'choose Use the data folder under Users & locks > Shared folder, then reopen the app.')
        if op=='settings-folder-save' and self._selected_folder and str(self._selected_folder)==q.get('folder') and shared_root.is_network(self._selected_folder):
            # A network folder: the databases stay local; join the shared workspace there, or share this PC's data in it.
            import shared_mode
            folder,self._selected_folder=self._selected_folder,None
            return self._start(shared_mode.use_folder,self,folder,q.get('new')=='1')
        if op=='archive-months':return archive.months(self._data)
        if op=='archive-list':return self._start(archive.listing,self._data)
        if op=='archive-check':return self._start(archive.check,self._data,archive.picks(q.get('picks')),self._say)
        if op in ('archive-put','archive-back'):
            picks=archive.picks(q.get('picks'));save=self._sharing.run if self._sharing else (lambda label,fn:fn())
            def moving():return archive.move(self._data,picks,q.get('reason',''),self._actor,op=='archive-put',save,self._say)
            moving.saves_itself=True  # each register is a save of its own
            return self._start(moving)
        if op=='settings-history':return workspace.history(self._data,self._actor)
        if op=='settings-group-remove':return workspace.remove_group(self._data,self._actor,q.get('name',''))
        if op=='settings-user-remove':return workspace.remove_user(self._data,self._actor,q.get('account',''))
        if op=='settings-staff-add':return workspace.add_staff(self._data,self._actor,q.get('text',''),q.get('group_name',''))
        if op=='feature-list':return workspace.feature_list(self._data,self._actor)
        if op=='feature-save':
            changes=json.loads(q.get('changes') or '{}')
            return workspace.feature_save(self._data,self._actor,q.get('scope'),q.get('name',''),changes)
        if op in ('settings-group-save','settings-user-save','settings-folder-save'):
            with self._lock:
                if self._busy(() if op=='settings-folder-save' else ('compute',)):raise ValueError('Wait for the current job to finish.')
                if op=='settings-group-save':
                    result=workspace.save_group(self._data,self._actor,q)
                elif op=='settings-user-save':
                    result=workspace.save_user(self._data,self._actor,q)
                else:
                    if not self._selected_folder or str(self._selected_folder)!=q.get('folder'):raise ValueError('Browse for the target folder first.')
                    result=workspace.choose_folder(self._data,self._selected_folder,self._actor,self._profile,q.get('new')=='1')
                    self._selected_folder=None
                return result
        if op=='settings-folder-pick':
            import webview
            if not self._profile:raise ValueError('The command line has overridden the data folder.')
            v=self._window.create_file_dialog(webview.FOLDER_DIALOG,directory=str(self._data),allow_multiple=False)
            with self._lock:self._selected_folder=Path(v if isinstance(v,str) else v[0]) if v else None
            return str(self._selected_folder) if self._selected_folder else ''
        if op=='settings-folder-open':
            if sys.platform!='win32':raise ValueError('Open in Explorer is available on Windows.')
            os.startfile(str(self._data));return 'Opened the current workspace in File Explorer.'

        if op=='appearance':
            return dict(themes=[[k,name,note] for k,(name,note,_) in appearance.THEMES.items()],shapes=[[k,*v] for k,v in appearance.SHAPES.items()],motions=[[k,*v] for k,v in appearance.MOTIONS.items()],styles=[dict(v,key=k) for k,v in report_style.STYLES.items()],numbers=[[k,*v] for k,v in report_style.NUMBERS.items()])
        if op=='save-appearance':
            changes={k:q[k] for k in LOOK if k in q}
            if not changes or any(not isinstance(v,str) or v not in LOOK[k][1] for k,v in changes.items()):raise ValueError('Choose a listed option.')
            self._write_preferences(**changes); report_style.use(self._prefs['report_style']); report_style.numbers(self._prefs['document_numbers']);return changes
        if op=='dashboard':return dashboard.read(self._data,q,perms['off'])
        if op=='dashboard-comments':return dashboard.comments(self._data,q,perms['off'])
        if op=='dashboard-items':return dashboard.items(self._data,q,perms['off'])
        if op=='dashboard-export':
            dest=self._dialog(save=True,filename='17029_Dashboard.xlsx')
            return self._start(dashboard.export,self._data,q,self._xlsx_path(dest),perms['off']) if dest else None
        if op=='open-tab':
            # Debit and Credit are the same page for two sets of subnominals: it opens anew, so that nothing of the one stays on the other.
            tab,go=q.get('tab'),json.loads(q.get('go') or 'null')
            if tab not in ('debit','credit') or go is not None and (not isinstance(go,dict) or any(k not in ('page','sub','period','doc','remark','issue','case') or not isinstance(v,str) or len(v)>500 for k,v in go.items())):
                raise ValueError('Choose Debit or Credit.')
            return self._page(tab,go,q.get('year') or '')
        if op=='overview':return dict(hidden=True) if 'home.figures' in perms['off'] else features.trim_overview(overview.read(self._data,allowed,(self._actor,perms['level']=='admin')),perms['off'])
        if op=='reco-due':
            # Only for who may run it, and in the year that is worked in.
            rows=reco_month.due(self._data,self._tl.reach if q.get('whole')=='1' else allowed) if self._data==self._home and reco_month.PART not in perms['off'] and perms['level']!='viewer' else []
            # What the person said about it stays until the app is closed: Later, and Go on without, for a subnominal and its month.
            key=[f"{r['sub']} {r['month']}" for r in rows]
            if q.get('later')=='1':self._reco_later=self._reco_later|set(key)
            self._reco_passed=self._reco_passed|{x for x in str(q.get('pass') or '').split(',') if x}
            return dict(rows=[dict(r,passed=k in self._reco_passed) for r,k in zip(rows,key)],later=bool(key) and set(key)<=self._reco_later)
        if op=='sub-overview':return movement.overview(self._data)
        if op=='sub-movement':
            with closing(offsets.connect(self._data)) as c:return dict(movement.table(c,[engine.normalize_sub(q.get('sub',''))]),headers=movement.HEAD,lines=movement.lines(c,[engine.normalize_sub(q.get('sub',''))]))
        if op=='look':return naming.read(self._data)
        if op=='look-save':
            names=naming.save(self._data,q,self._actor)
            _titled(self._window,names['app'])
            return names
        if op=='overview-documents':return overview.documents(self._data)
        if op=='report-logo':return report_logo.info(self._data)
        if op=='report-logo-pick':
            path=self._dialog(slot='Logo')
            return report_logo.read(path) if path else None
        if op=='report-logo-save':return report_logo.save(self._data,q,self._actor)
        if op=='closing-day':return closing_day.info(self._data)
        if op=='closing-day-save':return closing_day.save(self._data,q,self._actor)
        if op=='month-lines':return month_lines.listing(self._data,q)
        if op=='month-lines-export':
            month_lines._asked(q);dest=self._dialog(save=True,filename=f"17029_Lines_{q.get('first','')}_to_{q.get('last') or q.get('first','')}.xlsx")
            return self._start(month_lines.export,self._data,q,self._xlsx_path(dest)) if dest else None
        if op=='ar-export':
            dest=self._dialog(save=True,filename='17029_Manual_Items.xlsx' if q.get('kind') else '17029_Receivables_Pending.xlsx')
            return self._start(receivables.export,self._data,q,self._xlsx_path(dest)) if dest else None
        if op in ('period-transactions','reconciled-detail'):
            return close_tools.transactions(self._data,q.get('period',''),q.get('sub',''),q.get('state','all'),q.get('page',0),q.get('size',25),q['key'] if op=='reconciled-detail' else '')
        if op in ('period-pack','workspace-backup','period-export','reconciled-export'):
            period=engine.period_key(q['period']) if op.startswith('period-') else ''
            key=q['key'].strip().upper() if op=='reconciled-export' else ''
            if op=='reconciled-export':
                if not key:raise ValueError('Enter a reconciliation code.')
                close_tools.row_query(key=key)
            suffix='.zip' if op in ('period-pack','workspace-backup') else '.xlsx'
            names={'period-pack':f'17029_{period}_Period_Pack.zip','workspace-backup':'17029_Workspace_Backup.zip','period-export':f'17029_{period}_Transactions.xlsx','reconciled-export':f"17029_{key.replace('/', '_')}_Detail.xlsx"}
            dest=self._dialog(save=True,filename=names[op])
            if not dest:return None
            if not dest.suffix:dest=dest.with_suffix(suffix)
            if dest.suffix.lower()!=suffix:raise ValueError('Save as '+suffix+'.')
            if op=='period-pack':return self._start(close_tools.period_pack,self._data,period,dest)
            if op=='workspace-backup':return self._start(close_tools.backup,self._data,dest,tuple(a for a in datastore.AREAS if a!=originals.FOLDER or q.get('originals')!='0'))
            if dest.resolve().is_relative_to(self._data.resolve()):raise ValueError('Export outside the live workspace folder.')
            sub=engine.normalize_sub(q['sub']) if q.get('sub','').strip() else ''
            return self._start(close_tools.workbook,self._data,dest,period,sub,q.get('state','all'),key)
        if op=='preferences':
            with self._prefs_lock: return dict(self._prefs)
        if op=='save-preferences':
            n=int(q.get('size',''))
            if n not in (10,25,50,100): raise ValueError('Invalid row count.')
            self._write_preferences(page_size=n)
            return {'page_size':n}
        if op in ('pool-list','ar-pending'):
            result=pool.list_rows(self._data,q.get('sub',''),q.get('period',''),q.get('page',0),q.get('size',25),op=='ar-pending',op=='pool-list' and q.get('original')=='yes',op=='pool-list',q.get('doc',''),q.get('remark',''),q.get('account',''),q.get('order',''),q.get('kind','') if op=='ar-pending' else '',layouts.asked(q) if op=='pool-list' else None)
            hide=entry_ops.beside(perms) if op=='pool-list' else None
            if hide is not None:result.update(groups=register_values.columns(hide,self._data),values=register_values.standing(self._data,q.get('sub',''),hide))  # their headings; the values follow (values-page)
            return result
        if op=='annotation-read':return reports.read_line(self._data,q['uid'])
        if op=='annotation-save':return self._start(reports.save_line,self._data,q['uid'],q['version'],{k:q[k] for k in (*reports.META,*more_notes.FIELDS,'order') if k in q},allowed)
        if op.startswith('notes-') and op not in entry_ops.OPS:return self._notes(op,q,perms,allowed)
        if op in entry_ops.OPS:return entry_ops.run(self,op,q,perms,allowed)
        if op in computations.OPS:return computations.OPS[op](self,q,perms,allowed)
        if op in opening_parts.OPS:return opening_parts.OPS[op](self,q,perms,allowed)
        if op.startswith('ccd-diff-'):return self._ccd_diff(op,q)
        if op=='report-summary':return self._start(lambda:features.trim_report(reports.summary(self._data,q.get('sub',''),q.get('age_mode')=='detailed',q.get('age_status')=='next-month',q.get('age_day','')),perms['off']))
        if op=='report-export':
            kind=q['kind']
            if kind=='template':
                workspace.authorize(perms,'notes-file',{})
                workspace.require_scope(perms,q.get('sub',''))
            names={'template':'17029_Annotations_Template.xlsx','report':'17029_Reconciliation_Ageing.xlsx'}
            if kind not in names:raise ValueError('Invalid export.')
            dest=self._dialog(save=True,filename=names[kind])
            if not dest:return None
            if not dest.suffix:dest=dest.with_suffix('.xlsx')
            if dest.suffix.lower()!='.xlsx':raise ValueError('Save the export as .xlsx.')
            return self._start(lambda:reports.export(self._data,kind,q.get('sub',''),q.get('period',''),dest,q.get('age_mode')=='detailed',q.get('view','all'),q.get('age_status')=='next-month',at=q.get('age_day','')))
        if op=='next-tag':return self._start(related.tag,self._data,q['sub'],q['period'],self._actor)
        if op=='short-list':return short_over.listing(self._data,q)
        if op=='short-configure':return self._start(short_over.configure,self._data,q,self._actor)
        if op=='short-preview':
            with self._lock:self._files.pop('Short / Over preview',None)
            path=self._dialog(slot='Short / Over')
            if path:
                def prepare_short():
                    result=short_over.replace(self._data,path,q,self._actor)
                    with self._lock:self._files['Short / Over preview']=(path,result['proof'])
                    return result
                return self._start(prepare_short)
            return None
        if op=='short-commit':
            with self._lock:entry=self._files.get('Short / Over preview')
            if not entry or entry[1]!=q.get('proof'):raise ValueError('Preview the current CSV first.')
            return self._start(short_over.replace,self._data,entry[0],q,self._actor,entry[1])
        if op=='short-export':
            if q.get('view') not in ('open','archive','history'):raise ValueError('Select open lines, archive or history.')
            dest=self._dialog(save=True,filename='17029_Short_Over.xlsx')
            if dest:
                dest=self._xlsx_path(dest)
                if dest.resolve().is_relative_to(self._data.resolve()):raise ValueError('Save outside the live workspace.')
                return self._start(short_over.listing,self._data,q,dest)
            return None
        if op=='ref-codes':return ticket360.settings(self._data,q['role'])
        if op=='ref-configure':return ticket360.configure(self._data,q['role'],q['codes'],q['reason'],self._actor)
        if op=='ref-search':return ticket360.reference(self._data,q['role'],q.get('doc',''),q.get('period',''),q.get('page',0),q.get('size',25))
        if op=='storage-status':return self._start(storage.status,self._data,q.get('days',storage.KEEP_DAYS),self._ahead.earlier())
        if op=='prepared-state':return self._ahead.state()
        if op=='prepared-progress':return self._start(prepared.progress,self._data)
        if op=='prepared-switch':
            prepared.switch(self._data,q.get('on')=='1',self._actor);self._ahead.look(True)
            return self._ahead.state()
        if op=='prepared-clear':return self._start(prepared.clear,self._data,self._ahead.earlier(),self._say)
        if op=='restore-pick':
            path=self._dialog(slot='Backup')
            if not path:return None
            def look():
                self._drop_backup()
                held=datastore.own_folder('restore')
                try:found=restore.check(self._data,path,Path(held.name),self._actor,self._say)
                except BaseException:held.cleanup();raise
                with self._lock:self._files['backup']=dict(path=path,work=held)
                return found
            return self._start(look)
        if op=='restore-apply':
            with self._lock:kept=self._files.get('backup')
            if not kept or q.get('confirm')!='RESTORE':raise ValueError('Choose the backup, then type RESTORE to confirm.')
            save=(lambda label,fn:self._sharing.run(label,fn,long=True)) if self._sharing else (lambda label,fn:fn())
            def back():
                done=restore.apply(self._data,kept['path'],Path(kept['work'].name),q.get('access')=='1',q.get('reason',''),self._actor,save,self._say)
                self._drop_backup();people.load(self._data)
                return done
            back.saves_itself=True  # the copy of the present state is made before the first save
            return self._start(back)
        if op=='originals-clear':return self._start(originals.clear,self._data,q.get('month',''),q.get('count',''),self._actor)
        if op=='storage-compact':return self._start(storage.pack,self._data,self._say)
        if op=='storage-clean':return self._start(storage.clean,self._data,q['days'],q['count'],self._say,q.get('what','drafts'))
        if op=='files-pick':return self._files_pick(q.get('role'))
        if op=='files-load':return self._files_load(q)
        if op=='originals':return originals.listing(self._data,perms['off'])
        if op=='original-save':
            name=originals.find(self._data,q,perms['off'])[0]
            dest=self._dialog(save=True,filename=name)
            return self._start(originals.save,self._data,q,dest if dest.suffix else dest.with_suffix(Path(name).suffix),perms['off']) if dest else None
        if op=='register-files':return registers.files(self._data,q.get('role'))
        if op=='register-month':return registers.set_month(self._data,q.get('role'),q.get('id'),q.get('period',''),q.get('reason',''),self._actor)
        if op=='register-remove':return self._start(registers.remove,self._data,q.get('role'),q.get('id'),q.get('reason',''),self._actor,self._say)
        if op=='register-export':
            role=q.get('role')
            if role not in registers.TABLES:raise ValueError('Choose a listed register.')
            dest=self._dialog(save=True,filename='17029_'+role.replace(' ','_')+'.xlsx')
            return self._start(registers.export,self._data,role,q,self._xlsx_path(dest)) if dest else None
        if op=='emd-search':return emd.search(self._data,q.get('doc',''),q.get('period',''),q.get('page',0),q.get('size',25))
        if op=='rates-search':return rates.search(self._data,q.get('ccy',''),q.get('period',''),q.get('page',0),q.get('size',25))
        if op.startswith('360-'):return self._view360(op,q,perms)
        if op=='open-check':return self._start(open_checks.run,self._data,q.get('kind',''),q.get('sub',''),q.get('page',0),q.get('size',25))
        if op=='open-check-export':
            dest=self._dialog(save=True,filename='17029_Open_Pool_Checks.xlsx')
            kinds=[k for k in open_checks.CHECKS if 'pool.'+k not in perms['off']]
            return self._start(open_checks.export,self._data,q.get('sub',''),self._xlsx_path(dest),kinds) if dest else None
        if op=='split-read':return split.read(self._data,q['uid'],allowed)
        if op=='split-list':return split.history(self._data,q.get('sub',''),of=q['of'] if bulk_split.is_list(q.get('of')) else '')
        if op in ('split-template','split-file','split-paste','split-check','split-apply','split-back'):return self._splits(op,q,perms,allowed)
        if op=='ar-read':return receivables.read(self._data,q.get('uid',''),allowed)
        if op=='ar-suggest':return self._start(receivables.suggest,self._data,q.get('uid',''),allowed)
        if op=='ar-split':return self._start(receivables.split_off,self._data,q.get('uid',''),json.loads(q.get('parts') or '[]'),q.get('reason',''),q.get('accept',''),self._actor,allowed)
        if op=='line-split':return self._start(split.split,self._data,q['uid'],json.loads(q.get('parts') or '[]'),q.get('reason',''),self._actor,allowed)
        if op=='line-join':return self._start(split.undo,self._data,q['uid'],q.get('reason',''),self._actor,allowed)
        if op=='reopen-check':return self._start(reopen.reopen,self._data,q.get('keys',''),self._actor,allowed)
        if op=='reopen-apply':
            if q.get('confirm')!='1' or not q.get('proof'):raise ValueError('Check the cases and confirm first.')
            return self._start(reopen.reopen,self._data,q.get('keys',''),self._actor,allowed,q['proof'],q.get('reason',''))
        if op=='manual-take':return self._start(lambda:manual_items.take(self._data,q.get('sub',''),allowed,self._say))
        if op=='ar-ccd':return self._start(lambda:split.from_ccd(self._data,q['sub'],self._actor,allowed,self._say))
        if op.startswith('manual-') and op in ('manual-template','manual-load','manual-add'):return self._manual_month(op,q,perms)
        if op=='paid-search':return related.paid_search(self._data,q.get('doc',''),q.get('period',''),q.get('page',0),q.get('size',25))
        if op=='ticket-search':return tickets.search(self._data,q.get('doc',''),q.get('period',''),q.get('page',0),q.get('size',25))
        if op=='ticket-recalculate':
            save=self._sharing.run if self._sharing else (lambda label,fn:fn())
            def links():return tickets.recalculate(self._data,q['sub'],q.get('period',''),allowed,self._actor,q.get('years',''),save,self._say)
            links.saves_itself=True  # a short save at the end
            return self._start(links)
        if op=='reco-generate':return self._start(lambda:offsets.generate(self._data,q['sub'],q['tolerance'],q['mode'],q.get('basis','document'),q.get('at_once') or 'all',q.get('others')=='1',q.get('proof') or None))
        if op=='reco-steps':return reco_steps.read(self._data,self._actor,features.orders(perms))
        if op=='reco-steps-save':return reco_steps.save(self._data,q,self._actor,features.orders(perms))
        if op=='reco-steps-run':
            order=reco_steps.asked(self._data,q,self._actor,features.orders(perms))
            return self._start(lambda:reco_steps.run(self._data,q['sub'],q['tolerance'],q['mode'],q.get('basis') or 'document',order,q.get('proof') or ''))
        if op=='reco-ready':return dashboard.ready_list(self._data,self._tl.reach)
        if op in ('reco-check','reco-steps-check','reco-approve-check','manual-check'):
            order=reco_steps.asked(self._data,q,self._actor,features.orders(perms)) if op=='reco-steps-check' else None
            def look():
                kept=(reco_check.steps(self._data,q['sub'],q['tolerance'],q['mode'],q.get('basis') or 'document',order) if op=='reco-steps-check' else reco_check.run(self._data,q['sub'],q['tolerance'],q['mode'],q.get('basis','document'),q.get('at_once') or 'all',q.get('others')=='1') if op=='reco-check' else
                      reco_check.manual(self._data,q['sub'],json.loads(q.get('ids') or '[]'),q.get('tolerance'),allowed,q.get('issue') or 0) if op=='manual-check' else
                      reco_check.approval(self._data,q['mode'],json.loads(q['keys']) if q.get('keys') else None,q.get('sub',''),allowed))
                with self._lock:old=self._files.get('reco check');self._files['reco check']=kept
                if old:old.close()
                return kept.stats
            return self._start(look)
        if op=='reco-check-export':
            with self._lock:kept=self._files.get('reco check')
            if not kept or kept.stats['proof']!=q.get('proof',''):raise ValueError('Check again before saving the details.')
            dest=self._dialog(save=True,filename=f"17029_Reconciliation_{kept.stats['sub']}_to_confirm.xlsx")
            return self._start(reco_check.export,self._data,kept,self._xlsx_path(dest)) if dest else None
        if op=='reco-approve':return self._start(offsets.approve,self._data,q['key'].split(',') if isinstance(q['key'],str) and ',' in q['key'] else q['key'],q['mode'],q['reason'],allowed)
        if op=='reco-all-preview':return self._start(offsets.preview_all,self._data,q['sub'],allowed)
        if op=='reco-all-approve':return self._start(offsets.approve,self._data,None,q['mode'],q['reason'],allowed,q['sub'],q['proof'])
        if op=='reco-detail':return offsets.detail(self._data,q['key'],q.get('page',0),q.get('size',25))
        if op in ('reco-proposals','reco-offsets'):
            return offsets.listing(self._data,op[5:],q.get('sub',''),q.get('page',0),q.get('size',25),*((q.get('doc',''),q.get('period','')) if op=='reco-offsets' else ()))
        if op in ('export-pool','export-offsets'):
            kind=op[7:]
            dest=self._dialog(save=True,filename='17029_Exception_Pool.xlsx' if kind=='pool' else '17029_Offset_Pool.xlsx')
            if not dest:return None
            if not dest.suffix:dest=dest.with_suffix('.xlsx')
            if dest.suffix.lower()!='.xlsx':raise ValueError('Save the export as .xlsx.')
            hide=entry_ops.beside(perms) if kind=='pool' else None;layout=None
            if kind=='pool':  # layout: its ID, 0 for the columns as delivered, nothing for the one that counts for this person
                with closing(offsets.connect(self._data)) as c:layout=layouts.chosen(c,'excel',self._actor) if q.get('layout','')=='' else layouts.find(c,'excel',q['layout'],self._actor) if int(q['layout']) else None
            more=layouts.asked(q) if kind=='pool' else None
            return self._start(lambda:offsets.export_data(self._data,kind,q.get('sub',''),q.get('period',''),dest,q.get('doc',''),q.get('remark',''),q.get('account',''),hide,layout,more,q.get('order','') if kind=='pool' else ''))
        if op=='opening-dashboard':return self._start(oc.dashboard,self._data)
        if op=='opening-amend-template':
            dest=self._dialog(save=True,filename='17029_Editable_Opening.xlsx')
            return self._start(oc.template,self._data,q['sub'],self._xlsx_path(dest)) if dest else None
        if op=='opening-amend-preview':
            with self._lock:self._files.pop('opening amendment',None)
            path=self._dialog(slot='Opening pool')
            return self._start(self._preview_amend,self._xlsx_path(path,False)) if path else None
        if op=='opening-amend':
            with self._lock:entry=self._files.get('opening amendment')
            if q.get('confirm')!='1' or not entry:raise ValueError('Preview and confirm the amendment first.')
            return self._start(oc.amend,self._data,entry[0],self._actor,True,q.get('reason',''),entry[1])
        if op.startswith('lookup-'):return self._lookup(op,q,perms)
        if op=='custom-catalog':return rb.catalog(self._data,features.trim_tables(rb.MODELS,perms['off']))
        if op=='custom-list':return rb.view_reports(self._data,self._actor)
        if op=='custom-save':return rb.save_report(self._data,self._actor,q['name'],q['definition'])
        if op=='custom-run':return self._start(rb.execute,self._data,q['definition'])
        if op=='custom-export':
            dest=self._dialog(save=True,filename='17029_Custom_Report.xlsx')
            return self._start(rb.execute,self._data,q['definition'],self._xlsx_path(dest)) if dest else None
        if op=='relation-preview':return self._start(rb.relation_preview,self._data,q['key'],json.loads(q['change']))
        if op=='relation-save':
            return self._start(rb.save_relationship,self._data,q['key'],json.loads(q['change']),self._actor,q.get('reason',''),json.loads(q['previous']))
        if op=='opening-status':return pool.opening_status(self._data,q['sub'])
        if op=='opening-current':
            status=pool.opening_status(self._data,q['sub'])
            if status['reason']:raise ValueError(status['reason'])
            dest=self._dialog(save=True,filename=f"17029_{status['sub']}_Opening_Items.xlsx")
            if not dest:return None
            if not dest.suffix:dest=dest.with_suffix('.xlsx')
            if dest.suffix.lower()!='.xlsx':raise ValueError('Save the opening workbook as .xlsx.')
            return self._start(pool.export_opening,self._data,status['sub'],q['revision'],dest)
        if op=='opening-delete':return self._start(pool.delete_opening,self._data,q['sub'],q['revision'],q['reason'],q['confirm'])
        if op=='opening-template':
            values=ow.fields(q)
            dest=self._dialog(save=True,filename='17029_Opening_Pool_Template.xlsx')
            if dest:
                if not dest.suffix:dest=dest.with_suffix('.xlsx')
                if dest.suffix.lower()!='.xlsx':raise ValueError('Save the template as .xlsx.')
                return ow.save(dest,values)
            return None
        if op=='opening-preview':
            path=self._dialog(slot='Opening pool')
            if path:
                with self._lock:self._files.pop('Opening pool',None)
                return self._start(self._preview_opening,path)
            return None
        if op=='pool-opening':
            with self._lock: picked=self._files.get('Opening pool')
            if not picked or not isinstance(picked,tuple):raise ValueError('Choose and preview the opening file first.')
            path,sha=picked
            if 'revision' in q and engine.normalize_sub(q['sub'])!=q.get('edit_sub'):
                raise ValueError('The replacement file must use the selected subnominal.')
            return self._start(pool.opening,self._data,q['sub'],q['period'],q['closing'],path,sha,q.get('revision'),q.get('reason',''),q.get('rest')=='1')
        if op=='ar-clear':
            slot='Receivables breakup'
            with self._lock: path=self._files.get(slot)
            if not path: raise ValueError('Choose the '+slot+' file first.')
            return self._start(pool.clear,self._data,path,q.get('sub',''),q.get('period',''))
        if op=='pool-release':
            if q.get('confirmed')!='yes':raise ValueError('Confirm posting to the local Exception Pool.')
            return self._start(self._release_job(q['run'].strip(),coord_ops.scopes_of(q),q.get('mode','exact'),q.get('reason','')))
        if op=='names':return people.mine(self._data,self._actor)
        if op=='name-save':
            people.save(self._data,self._actor,q.get('name',''))
            return people.mine(self._data,self._actor)
        if op=='side-list':return sides.listing(self._data)
        if op=='sub-parts':return sides.switches(self._data)
        if op=='sub-parts-save':return self._start(sides.switch,self._data,q.get('subs','').replace(',',' ').split(),q.get('part',''),q.get('on')=='1',self._actor)
        if op=='erase-look':return self._start(erase.look,self._data,q.get('sub',''),q.get('what',''),self._say)
        if op=='erase-history':return erase.history(self._data)
        if op=='erase-apply':
            def gone():return erase.erase(self._data,q.get('sub',''),q.get('what',''),q.get('reason',''),q.get('confirm',''),q.get('proof',''),self._actor,self._sharing.run if self._sharing else (lambda label,fn:fn()),self._sharing,self._say)
            gone.saves_itself=True  # each database is a save of its own
            return self._start(gone)
        if op=='side-save':return self._start(sides.save,self._data,q.get('sub',''),q.get('to',''),q.get('debit',''),q.get('nominal',''),q.get('reason',''),self._actor)
        if op=='subnominals':return operations.registry(self._data)
        if op=='subnominal-save':return self._start(operations.status,self._data,q['sub'],q['active'],q['reason'])
        if op=='source-remove':return self._start(intake.remove,self._data,int(q['id']),q['reason'])
        if op=='manual-search':return operations.search(self._data,q,allowed)
        if op=='manual-preview':return operations.check(self._data,q['sub'],listed(q.get('ids')),allowed,tol=q.get('tolerance'),issue=q.get('issue') or 0)
        if op=='manual-commit':
            if not q.get('proof'):raise ValueError('Preview selection before committing.')
            return self._start(operations.check,self._data,q['sub'],listed(q.get('ids')),allowed,q['proof'],q['reason'],q.get('tolerance'),q.get('issue') or 0)
        if op=='manual-impact-list':return operations.impacts(self._data,q.get('sub',''))
        if op=='manual-impact-post':
            codes=None if q.get('codes')=='all' else listed(q.get('codes'))
            return self._start(operations.post_impacts,self._data,q.get('sub',''),codes,q.get('reason',''),allowed)
        if op=='manual-tolerance':return operations.tolerance_info(self._data)
        if op=='manual-tolerance-save':return operations.save_maximum(self._data,q.get('maximum',''),q.get('reason',''),self._actor)
        if op.startswith('input-review-'):return self._review(op,q)
        if op=='files': return engine.inventory(self._data)
        if op=='files-board': return dict(loaded.board(self._data,perms['off']),mine=None if perms['subs']=='*' else perms['subs'].split(','))
        if op=='files-who': return self._start(loaded.find,self._data,self._coord.root)
        if op=='job':
            with self._lock: f=self._jobs.get(q.get('id'))
            if not f: raise ValueError('Unknown or expired job.')
            if f.done():
                fact=self._facts[q['id']];at=(self._tl.came or '').split(' ')[0]
                if not at or at==fact['page']:fact['seen']=True  # on another screen meanwhile: the bar at the top still offers the result
                return {'state':'done','result':f.result()}
            step=self._steps.get(q.get('id'),'')
            return {'state':'running','step':step if isinstance(step,str) else step['text']}
        if op=='job-stop':return self._stop_job(q.get('id',''))
        if op=='jobs-all':
            with self._lock:return jobs.everything(self._facts,self._jobs,self._steps,self._past)
        if op=='jobs-now':
            with self._lock:
                if q.get('seen') in self._facts:self._facts[q['seen']]['seen']=True
                return jobs.listing(self._facts,self._jobs,self._steps)
        if op=='upload':
            with self._lock: path=self._files.get(q.get('role'))
            if not path: raise ValueError('Choose an input file first.')
            return self._start(self._upload,path,q)
        if op=='ccd': return self._start(engine.ccd_lookup,self._data,q['invoice'],q['currency'],q['period'],q['expected'])
        if op=='input-versions':return loaded.versions(self._data)
        if op=='activate':
            with self._lock:
                if self._busy(('compute',)): raise ValueError('Wait for the current job to finish.')
                return gen.activate(self._data,int(q['id']))
        if op=='release-options':
            import re
            run=q.get('run','')
            if not re.fullmatch('[0-9a-f]{32}',run):raise ValueError('Invalid run ID.')
            if not perms['release'] and perms['level']!='admin':return []
            path=datastore.area(self._data,'exception-runs')/run/'summary.json'
            if not path.is_file():raise ValueError('Generation run not found.')
            return close_tools.release_table(self._data,json.loads(path.read_text(encoding='utf-8')),allowed,q['run'].strip())
        if op=='generate':
            periods=close_tools.period_range(q['from_period'],q['to_period']) if 'from_period' in q else q['periods']
            selection=gen.scopes(q['subs'],periods)
            for sub in {sub for sub,_ in selection}:workspace.require_scope(perms,sub)
            with closing(pool.db(self._data)) as c:
                for sub in {sub for sub,_ in selection}:
                    if not operations.enabled(c,sub):raise ValueError(f'{sub} is inactive and read-only.')
            treat=[t for t in q.get('treat','').split(',') if t]
            if q.get('slp_missing_doc')=='1':treat.append('placeholder')
            if q.get('interim_ccd')=='1':treat.append('interim')
            if q.get('ccd_part')=='1':treat.append('part')
            def made():return self._advised(gen.batch(self._data,selection,uuid4().hex,treat=treat,way=q.get('rates') or 'differ'))
            made.saves_itself=True
            return self._start(made)
        if op=='run-issues':
            dest=self._dialog(save=True,filename='17029_Generation_Issues.xlsx')
            return self._start(gen.export_issues,self._data,q['run'],self._xlsx_path(dest),self._say) if dest else None
        if op=='export':
            dest=self._dialog(save=True)
            if dest:
                if not dest.suffix: dest=dest.with_suffix('.xlsx')
                if dest.suffix.lower()!='.xlsx': raise ValueError('Save as an .xlsx workbook.')
                return self._start(gen.export,self._data,q['run'],dest)
            return None
        raise ValueError('Unknown operation.')

    def call(self, op, q):
        t=perf_counter()
        try:
            with stopping.guest(): return self._guard(self._call,op,q)
        finally: self._rest(perf_counter()-t>.3)


# Operations open to viewers that still save something, so on a shared workspace they are retried like other saves.
SHARED_WRITES={'pool-layout-save','pool-layout-use','pool-layout-remove','custom-save','relation-save','lookup-save','lookup-delete','name-save'}


def message_page(title,text):
    """A plain page for a problem found before the app can open."""
    return branding.page(title,text)


def _titled(window,name):
    """Give the window its name; when it cannot be changed now it has it at the next start."""
    if window is None or not hasattr(window,'set_title'):return
    try:window.set_title(name)
    except Exception:logging.exception('The name of the window could not be changed')


def listed(value):
    """A list sent by the page: the page joins arrays with commas (Line IDs and codes have none)."""
    if isinstance(value,str):return [x for x in value.split(',') if x] if value else []
    return value


def _check_computations(home):
    """Part of --self-test: an opening entered as one amount, its documents, and the computations."""
    home.mkdir();b=Bridge(home)
    def ask(op,**q):
        r=b.call(op,q)
        while r['ok'] and isinstance(r['value'],dict) and set(r['value'])=={'id'}:
            j=b.call('job',r['value'])
            if not j['ok'] or j['value']['state']=='done':r=j if not j['ok'] else dict(ok=True,value=j['value']['result'])
            else:time.sleep(.02)
        return r
    def good(op,**q):
        r=ask(op,**q)
        if not r['ok']:raise RuntimeError(f'Computation check failure in {op}: {r["error"]}')
        return r['value']
    try:
        with closing(pool.db(home)) as c,c:
            c.execute("INSERT INTO scope(sub,last,active,balance) VALUES('M164','2027-03',1,'100.00')")
            pool.insert(c,'M164','2027-03','SLP','2858000001','','','AED','100.00','100.00','x',1,'open')
        good('opening-total',sub='M205',period='2027-03',closing='250.00')
        made=good('part-file',text='Subnominal\tDocument Number\tAccounted Value (AED)\nM205\t2858000001\t100.00')
        good('part-add',proof=made['proof'],reason='Self-test')
        import guide
        guide.save(home,home/'manual.pdf');drawn=(home/'manual.pdf').read_bytes().count(b'/Subtype /Image')  # the text and the pictures of the manual are in the EXE
        if drawn!=len({b['name'] for c in guide.book() for s in c['sections'] for b in s['blocks'] if b['t']=='img'}):raise RuntimeError('The pictures of the user manual are missing.')
        done=good('compute-start',subs='M164,M205',kinds='reissue,registers,others')
        if done['done']!=6 or good('part-list')[0]['left']!='150.00':raise RuntimeError(f'Computation check failure: {done["text"]}')
    finally:b._close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data-dir',type=Path,help='Explicit override; disables saving a folder change')
    parser.add_argument('--default-data-dir',type=Path,default=Path(os.environ.get('LOCALAPPDATA') or str(Path.home()/'AppData'/'Local'))/'Project17029'/'data')
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--coord-test',type=Path,metavar='FOLDER',help='Test write locks on a shared folder; run on several PCs at once')
    parser.add_argument('--share-test',type=Path,metavar='FOLDER',help='Test shared data saves on a shared folder; run on several PCs at once')
    parser.add_argument('--clients',type=int,default=12)
    parser.add_argument('--seconds',type=int,default=60)
    parser.add_argument('--measure',type=Path,metavar='FOLDER',help='Measure table sizes and amount precision of a workspace (read-only)')
    parser.add_argument('--inputs',choices=('sqlite','parquet'),help='Route generation reads input lines from (default sqlite, or PROJECT17029_INPUTS)')
    parser.add_argument('--compare-generation',type=Path,metavar='FOLDER',help='Generate through both input routes and compare row by row (workspace unchanged)')
    parser.add_argument('--shared-folder',type=Path,metavar='FOLDER',help='Shared folder for write locks for this launch (overrides the PC setting)')
    parser.add_argument('--subs',default='M692,M164')
    parser.add_argument('--periods',default='')
    parser.add_argument('--allow-missing-slp-doc',action='store_true')
    parser.add_argument('--updated',type=Path,metavar='FILE',help='Used by an update: the new version was started by the old one')
    parser.add_argument('--update-test',type=Path,metavar='FOLDER',help='Install the version published in FOLDER, without a window')
    args=parser.parse_args()
    if args.inputs:
        import inputs
        inputs.set_mode(args.inputs)
    if args.compare_generation:
        import compare
        if not args.periods.strip():
            parser.error('--compare-generation needs --periods, for example --periods 2026-10')
        return compare.cli(args.compare_generation,args.subs,args.periods,args.allow_missing_slp_doc)
    if args.measure:
        import measure
        return measure.cli(args.measure)
    if args.coord_test:
        import coord_test
        return coord_test.cli(args.coord_test,args.clients,args.seconds)
    if args.update_test: return updates.check(args.update_test,args.updated)
    if args.share_test:
        import share_test
        return share_test.cli(args.share_test,min(args.clients,8),args.seconds)
    html=appearance.page()
    Bridge._html=html
    if args.self_test:
        if 'function waitForBridge' not in html or 'Generate Exceptions' not in html or 'id="coord-ui"' not in html: raise RuntimeError('Wrong bundled desktop UI')
        if 'id="ui-shell"' not in html or '[data-theme="glass"]' not in html: raise RuntimeError('Stylesheet or shell script missing from the bundled UI')
        if 'class="app-logo"' not in html or 'img-src data:' not in html: raise RuntimeError('App logo missing from the bundled UI')
        with TemporaryDirectory() as temp:
            b=Bridge(Path(temp))
            if b.call('files',{})!={'ok':True,'value':[]}: raise RuntimeError('Bridge inventory failure')
            if b.call('ar-pending',{}) != {'ok':True,'value':{'rows':[], 'total':0,'page':0, 'uids':[], 'manual':(0,'0.00')}}: raise RuntimeError('Pending pool bridge failure')
            for by in ('doc','line'):
                r=b.call('dashboard',{'by':by,'side':'debit'})
                if not r['ok'] or r['value']['rows'] or not r['value']['cards']: raise RuntimeError('Dashboard failure')
            st=b.call('coord-status',{'page':'page-home'})
            if not st['ok'] or not st['value']['sessions'] or not st['value']['sessions'][0]['me']: raise RuntimeError('Lock status failure')
            b._close()
            import inputs, amounts
            inputs.self_check(Path(temp)/'parquet-check')
            if amounts.migrate(Path(temp)) is not None: raise RuntimeError('Amount rounding check failure')
            # Bulk lookup: a pasted list against the pool, exported to a workbook.
            found=lookup.run(Path(temp),lookup.read_text('Doc\n0001\n'),json.dumps(dict(table='exception',columns=['line_uid'],
                             rules=[[dict(field='doc',how='ticket',input='Doc')]])),Path(temp)/'lookup.xlsx')
            if found['summary']['not_found']!=1: raise RuntimeError('Lookup check failure')
            # Shared workspace: share, join from a second copy, save on one and see it on the other.
            import replica
            root=Path(temp)/'share'; root.mkdir()
            ident=replica.share(Path(temp),root,replica_base=Path(temp)/'pc-a')
            other=Path(temp)/'pc-b'; replica.join(root,other,ident)
            mine=replica.Sharing(root,replica.replica_home(Path(temp)/'pc-a',ident),ident)
            theirs=replica.Sharing(root,other,ident)
            datastore.share_with(mine); datastore.share_with(theirs)
            try:
                mine.run('self-test',lambda:workspace.save_group(mine.home,workspace.account(),{'name':'Self test','level':'viewer','subs':'','release':'0','upload':'0'}))
                theirs.sync()
                if 'Self test' not in {g['name'] for g in workspace.access_list(other,workspace.account())['groups']}: raise RuntimeError('Shared workspace check failure')
            finally: datastore.share_with(None)
            _check_computations(Path(temp)/'computations')
        if sys.platform=='win32': import webview
        return
    import webview
    import shared_mode
    came=updates.taken_over(args.updated) if args.updated else {}  # started by the version before it
    if not came: updates.tidy()
    given=[a for i,a in enumerate(sys.argv[1:],1) if a!='--updated' and sys.argv[i-1]!='--updated']
    profile=None if args.data_dir else workspace.profile_file()
    def refused(exc):
        webview.create_window('Project 17029 | Shared workspace',html=message_page('The shared workspace cannot be opened',str(exc)),width=720,height=360)
        webview.start(gui='edgechromium', debug=False, http_server=False)
        return 1
    # Phase 4: a shared folder that holds a shared workspace means this PC works on the shared data.
    plan=None; notice={}  # notice: maintenance that keeps this person out now
    if not args.data_dir:
        try: folder=args.shared_folder or shared_root.configured()
        except ValueError: folder=None  # unreadable setting: shared_root.location says so below
        release=service.offered(folder) if folder and updates.own() else {}
        if release.get('required'):
            return service.show_gate(folder,release,given,f'You have version {version.current()}, which cannot be used any more. The new version takes its place; your data and settings stay as they are.')
        try: plan=shared_mode.detect(folder)
        except shared_mode.replica.Unshared as exc:
            return service.show_gate(folder,release,given,f'The shared workspace needs it: {exc}') if release else refused(exc)
        except ValueError: plan=None
        if plan and plan['online']: notice=service.held(plan['top'],workspace.account())
        if notice and not plan['need_join']: plan.update(online=False,notice='',mark=False)  # this PC's copy, without a look at the shared folder
    if plan:
        path,folder_warning=plan['home'],''
        path.mkdir(parents=True,exist_ok=True)
    else:
      try: path,folder_warning=workspace.startup_folder(args.data_dir,profile,args.default_data_dir)
      except (ValueError,OSError) as exc:
          # An explicit --data-dir, or a default folder that is not local: say why in a window instead of an error box.
          folder=args.data_dir or args.default_data_dir
          reason=str(exc) if isinstance(exc,ValueError) else f'{folder} does not exist or cannot be opened.'
          hint=(' Change the --data-dir value in the shortcut or command, then start the app again.' if args.data_dir
                else ' Start the app with --data-dir set to a folder on a local drive, for example --data-dir C:\\Project17029\\data.')
          if args.data_dir and shared_root.is_network(args.data_dir):
              hint=(' --data-dir needs a local folder. Start the app without it and choose the network folder in Settings > Data folder, '
                    'or, once the data is shared there, start it with --shared-folder and that folder.')
          webview.create_window('Project 17029 | Data folder',html=message_page('This data folder cannot be used',reason+hint),width=720,height=360)
          webview.start(gui='edgechromium', debug=False, http_server=False)
          return 1
    from logging.handlers import RotatingFileHandler
    logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(path/'desktop.log',maxBytes=2_000_000,backupCount=1,encoding='utf-8')])
    if folder_warning: logging.warning(folder_warning)
    sharing=None; shared_notice=(plan or {}).get('notice','')
    if plan:
        lock_folder,lock_source=plan['top']/'coord','the shared workspace'
        if not plan['need_join']:
            try: sharing=shared_mode.open_shared(plan,account=workspace.account()); shared_notice=plan['notice']
            except shared_mode.replica.Unshared as exc: return refused(exc)
            if not plan['online'] and shared_notice: logging.warning(shared_notice)
    else:
        try: lock_folder,lock_source=shared_root.location(path,args.shared_folder)
        except ValueError as exc:
            logging.warning('%s Locks stay in the data folder.',exc); lock_folder,lock_source=path/'coord','data folder (shared folder setting unreadable)'
    import amounts, compact
    joining=bool(plan and plan['need_join'])
    home=path if plan else years.current(path)  # the financial year that is worked in
    # Data folders of older versions are brought to this version's rules once, after a backup.
    upgrading=not joining and (amounts.needed(home) or compact.needed(home))
    b=Bridge(path,profile,lock_folder,lock_source,shared_root.profile_file(),defer=joining,top=plan and plan['top'],args=given)
    if sharing: b._share(sharing)
    b._desk.came=updates.news(path,came)
    if notice and not joining: b._desk.look(force=True)  # disconnected from the start
    def notices():
        if folder_warning: b._coord._notify('warning',folder_warning)
        if shared_notice: b._coord._notify('notice' if plan['online'] else 'warning',shared_notice)
    def opening(window):
        def step(text):
            try: window.evaluate_js('document.getElementById("step").textContent='+json.dumps(text+'…'))
            except Exception: pass
        if joining:
            # First start on a shared workspace: download this PC's copy, then open the app.
            while waits:=service.held(plan['top'],b._actor):
                step(f'Maintenance is running, planned until {service.clock(waits["until"])}: {waits["reason"]} The app opens by itself when it is over')
                time.sleep(service.maintenance.LOOK)
            try:
                b._share(shared_mode.open_shared(plan,account=b._actor,progress=step)); b._open()
            except Exception as exc:
                logging.exception('Opening the shared workspace failed')
                reason=str(exc) if isinstance(exc,(ValueError,OSError)) else 'An unexpected error occurred; see desktop.log.'
                window.load_html(message_page('The shared workspace could not be opened',reason+' Start the app again to retry.'))
                return
        messages=[]
        if upgrading or (joining and amounts.needed(home)):
            try:
                step('Checking stored amounts')
                messages.append(('notice',amounts.migrate(home)))
            except Exception as exc:
                logging.exception('Rounding stored amounts failed')
                messages.append(('lost',f'Stored amounts could not be rounded to 2 decimals ({exc}). Nothing was changed; new amounts are still rounded. Contact support with desktop.log.'))
        if upgrading:
            try: messages.append(('notice',compact.migrate(home,step)))
            except Exception as exc:
                logging.exception('The storage upgrade failed')
                window.load_html(message_page('This data folder could not be prepared for this version',f'{exc} Your data was not changed. Close any other window of the app, check the free space on the drive, and start the app again. Details are in desktop.log.'))
                return
        names=naming.current(home);_titled(window,names['app']);window.load_html(naming.dress(appearance.dress(html,b._prefs),names))
        for kind,message in messages:
            if message: b._coord._notify(kind,message)
        notices()
    try:
        w,h=b._prefs['width'],b._prefs['height']
        try:
            screen=webview.screens[0]
            w=min(w,max(420,screen.width-40)); h=min(h,max(360,screen.height-75))
        except (IndexError,AttributeError,RuntimeError): pass
        names=naming.current(home)
        first=branding.page(*(branding.JOINING if joining else branding.UPGRADING),busy=True) if joining or upgrading else naming.dress(appearance.dress(html,b._prefs),names)
        b._window=webview.create_window(names['app'],html=first,js_api=b,width=w,height=h,min_size=(420,360),text_select=True)
        b._window.events.closing += b._save_size_on_close
        if joining or upgrading: webview.start(opening,b._window,gui='edgechromium', debug=False, http_server=False)
        else:
            notices()
            webview.start(b._shrink, gui='edgechromium', debug=False, http_server=False)
    finally:
        b._close(); updates.closed()

if __name__=='__main__':
    if '--update-test' in sys.argv:  # it has no console either: what went wrong stands in the folder of the test
        try: sys.exit(main())
        except Exception:
            import traceback
            (Path(sys.argv[sys.argv.index('--update-test')+1])/'result.json').write_text(json.dumps(dict(error=traceback.format_exc())),encoding='utf-8')
            os._exit(1)
    if '--self-test' in sys.argv:
        # The EXE has no console, and would wait with a message box: say what failed in a file (build_windows.py shows it).
        try: main()
        except BaseException:
            import traceback
            Path('self-test.txt').write_text(traceback.format_exc(),encoding='utf-8')
            if sys.stderr: traceback.print_exc()
            os._exit(1)
        sys.exit()
    sys.exit(main())
