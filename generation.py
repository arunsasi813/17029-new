import intake
"""Generate document detail from archived originals, without mutating the pool."""
import json, re, sqlite3, tempfile, os
from pathlib import Path
from contextlib import closing, nullcontext
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
import engine as e
import datastore
import inputs as line_store
import rates

PROFILE='shared-append-v6'  # v6: exchange rate file used when the OF rate does not tie; older runs must be regenerated
REVIEW_LIMIT=Decimal('10.00')
DETAIL = ('Subnominal','Period','Type','Branch','Document Number','OF DOC','Invoice Number','Sale/Refund','Currency','Charged amount-final','Billed amount (signed)','Amount in Default Currency','Source file','Source coverage','Source line(s)','OF GL Date','CCD Billing Currency','Exchange Rate','Rate source')
SUMMARY = ('Subnominal','Period','Status','OF rows','Detail rows','Net OF Accounted Value (AED)','Generated AED','Generated minus OF (AED)','Blocking checks','Profile')
ISSUES = ('Subnominal','Period','Issue','Reference','Description')


def excel_rows(path, sheet, fields):
    from openpyxl import load_workbook
    with open(path,'rb') as stream:
        book=load_workbook(stream, read_only=True, data_only=True)
        try:
            if sheet not in book.sheetnames: raise ValueError(f'Workbook requires sheet {sheet!r}.')
            ws=book[sheet]
            it=ws.iter_rows(values_only=True)
            header=[str(x or '').strip() for x in next(it,())]
            if not set(fields).issubset(header) or any(header.count(f)!=1 for f in fields):
                raise ValueError(f'{sheet}: required headers: '+', '.join(fields))
            positions={f:header.index(f) for f in fields}
            for i,line in enumerate(it,2):
                if any(x is not None for x in line):
                    yield i,{f:line[j] if j<len(line) else None for f,j in positions.items()}
        finally: book.close()

EXCHANGE=('PROTYP','DOCNUM','EXCAMT','ACCCOD','FTNDAT')
AUX={'Exchange IT':('Select slpmoptrn',EXCHANGE)}


def money(x):
    if x is None: raise ValueError('Missing amount')
    return e.money(format(Decimal(str(x)), 'f') if isinstance(x,(int,float,Decimal)) else str(x))


def month(x):
    if isinstance(x,(date,datetime)): return x.strftime('%Y-%m')
    v=str(x or '').strip()
    try: return e.period_key(v)
    except ValueError: return e.ccd_process_date(v)[:7]


def archive(home,f,used):
    p=datastore.area(home,'objects')/f['sha']
    if not p.is_file(): raise ValueError(f"Archived original missing: {f['name']}")
    used.add(f['id'])
    return p


def inputs(c,role,period=None,sub=None):
    result=[]
    for row in intake.records(c,role,'official'):
        months,mode,subs=intake.record(row)
        if row['removed'] or (period and period not in months) or (sub and not intake.matches(mode,subs,sub)):continue
        if not row['months'] and role!='SLP':
            chosen=c.execute('SELECT file FROM active_generation_input WHERE role=? AND period=?',(role,row['coverage'])).fetchone()
            if chosen and chosen[0]!=row['id']:continue
        result.append(row)
    return sorted(result,key=lambda f:(f['coverage'],f['id']))


def required(c,role,p,sub=None):
    ff=inputs(c,role,p,sub)
    if not ff and role=='Exchange IT' and sub:
        for r in intake.records(c,role,'official'):
            months,mode,subs=intake.record(r)
            if r['months'] and not r['removed'] and p in months and not intake.matches(mode,subs,sub):
                return [] # Explicitly scoped out; the OF tie-out still applies.
    if not ff: raise ValueError(f'Upload official {role} for {sub or "all"} / {p}.')
    if role!='SLP' and len(ff)!=1: raise ValueError(f'Multiple official {role} files apply to {p}; resolve the overlap in Input Centre.')
    return ff


class CcdLines:
    """The CCD lines generation matches, read from the ccd table on a connection of their own.

    An upload is used only when an invoice needs its month, so on a shared workspace a PC loads the
    lines of the months it needs (datastore.need_lines) instead of every CCD file ever registered.
    """
    def __init__(self,home):
        self.home=home; self._c=None; self._ready=set()

    def close(self):
        if self._c is not None: self._c.close(); self._c=None

    def __enter__(self): return self
    def __exit__(self,*exc): self.close()

    def find(self,inv,ccy,f):
        if f['id'] not in self._ready:
            datastore.need_lines(self.home,'ccd',[f['id']]); self._ready.add(f['id'])
        if self._c is None: self._c=datastore.connect(self.home,'inputs',readonly=True)
        found=self._c.execute('SELECT line,doc,amount AS billed,charge,tag,charge_ccy,identity FROM ccd WHERE invoice=? AND currency=? AND file_id=? ORDER BY line',(inv,ccy,f['id'])).fetchall()
        for r in found:
            if r['identity'] is None: raise ValueError(f"{f['name']} line {r['line']}: the CCD4009 payment identity or charge amount is missing or invalid.")
        return found


def ordered(period,files):
    y,m=map(int,period.split('-')); i=y*12+m-1
    def fmt(j): return f'{j//12:04d}-{j%12+1:02d}'
    near=[period,fmt(i-1),fmt(i+1)]
    months={f['coverage'] for f in files}
    return near+sorted((m for m in months if m<near[1]),reverse=True)+sorted(m for m in months if m>near[2])


UNMATCHED=('Subnominal','Period','Invoice Number','OF file','OF line','OF DOC','OF GL Date','Currency','OF line entered','OF line AED','OF rate (raw)','Invoice expected','CCD billed found','Still required','Coverage checked','Next action','Reason')


def picked_ccd(find,by_month,order,inv,ccy,expected,trace=None):
    combined={}; total=e.ZERO
    trace=trace if trace is not None else {}
    trace.update(coverage=[],found=None)
    for period in order:
        group=by_month[period]
        if not group:
            trace['coverage'].append(f'{period}: not uploaded')
            continue
        hits=[]
        for f in group:
            found=find(inv,ccy,f)
            if found: hits.append((f,found))
        if not hits:
            trace['coverage'].append(f'{period}: no matching rows')
            continue
        trace['coverage'].append(f'{period}: candidate rows')
        if len(hits)>1: raise ValueError(f'Multiple official files contain the invoice in {period}. Choose one active version.')
        f,rr=hits[0]; local={}
        for r in rr:
            k=r['identity']; payload=(e.round2(r['billed']),e.round2(r['charge']),r['tag'],r['charge_ccy'])
            if k in local: raise ValueError(f'Repeated CCD payment identity within {period}; not allocating automatically.')
            local[k]=(r,f,payload)
            if k in combined and combined[k][2]!=payload: raise ValueError(f'CCD payment identity has conflicting values in {period}.')
        standalone=sum((e.round2(a[0]['billed']) for a in local.values()),e.ZERO)
        for k,v in local.items():
            if k not in combined: combined[k]=v; total+=e.round2(v[0]['billed'])
        trace['found']=total
        trace['coverage'][-1]=f'{period}: {len(local)} rows, signed {standalone}'
        if standalone==expected and total==expected and set(local)!=set(combined):
            raise ValueError(f'Ambiguous standalone and cumulative CCD tie in {period}.')
        if standalone==expected: return list(local.values())
        if total==expected: return list(combined.values())
    trace['found']=total
    raise ValueError(f'No official CCD match for signed OF entered {expected} {ccy}; cumulative candidate {total}.')


def scopes(subs,periods):
    ss=sorted({e.normalize_sub(s) for s in re.split(r'[,;\s]+',subs.strip()) if s})
    pp=sorted({e.period_key(s) for s in re.split(r'[,;\s]+',periods.strip()) if s})
    if not ss or not pp or len(ss)*len(pp)>120: raise ValueError('Select 1 to 120 subnominal/period combinations.')
    return [(s,p) for p in pp for s in ss]


SLP_PLACEHOLDER='123456789'
SLP_PLACEHOLDER_TYPE='SLP (missing document)'
SLP_PLACEHOLDER_WARNING='SLP_DOCUMENT_PLACEHOLDER'
RATE_NOTE='EXCHANGE_RATE'
NOTES=(SLP_PLACEHOLDER_WARNING,RATE_NOTE)  # listed with the issues, but they do not block a release

def generate(c,home,sub,period,profile,emit,issue,claimed,unmatched=lambda row: None,allow_missing_slp_doc=False,lines=None,ccd=None,fx=None,used=None):
    # lines: an inputs.Lines for the Parquet route; None reads the OF and SLP originals. ccd: a CcdLines.
    # fx: exchange rates by (currency, month). used: collects the ids of the files read.
    if used is None: used=set()
    if fx is None: fx=rates.current(c)
    if ccd is None:
        with CcdLines(home) as ccd: return generate(c,home,sub,period,profile,emit,issue,claimed,unmatched,allow_missing_slp_doc,lines,ccd,fx,used)
    count=0; net=e.ZERO; total=e.ZERO; nout=0; errors=0
    def problem(code,ref,description):
        nonlocal errors
        errors+=1;issue((sub,period,code,ref,description))
    def row(branch,doc,ofdoc,inv,tag,ccy,charge,billed,aed,f,line,gl_date='',billing_ccy='',rate=None,rate_source=''):
        nonlocal total,nout
        slp_fallback=branch=='SLP' and not doc and not ofdoc and allow_missing_slp_doc is True
        if slp_fallback:
            doc=SLP_PLACEHOLDER
            issue((sub,period,SLP_PLACEHOLDER_WARNING,f['name'],f'Line {line}: missing SLP document; {doc} is a display placeholder only.'))
        elif not doc and not ofdoc and branch!='Receivables': problem('MISSING_DOCUMENT',f['name'],f'Line {line} has no document reference.')
        total+=aed;nout+=1
        emit((sub,period,SLP_PLACEHOLDER_TYPE if slp_fallback else 'SLP' if branch in ('Manual invoice','Spreadsheet') else branch,branch,doc,ofdoc,inv,tag,ccy,charge,billed,aed,f['name'],f['coverage'],str(line),gl_date,billing_ccy,rate,rate_source))
    try:
        of=required(c,'OF',period,sub)[0]
        # Manual grouping follows the original OF query; spreadsheet branch remains row-level.
        manual={}; targets={}; dates={}; parents=defaultdict(list); feeder_dates=defaultdict(set); invoice_owners=defaultdict(set)
        path=archive(home,of,used); feed=lines.of_rows(path,period,sub) if lines else None
        for n,r in e.rows(path,'OF') if feed is None else feed:
            if r['Nominal']!='17029' or month(r['Financial Period'])!=period: continue
            inv=r.get('Invoice Number','').upper(); ccy=r['Currency'].upper()
            if re.fullmatch(r'\d+R',inv): invoice_owners[inv,ccy].add(r['Sub Nominal'].upper())
            if r['Sub Nominal'].upper()!=sub: continue
            if any(k not in r for k in ('Invoice Number','Document Seq Name','Document Number','Invoice Date')):
                raise ValueError('OF must include Invoice Number, Invoice Date, Document Seq Name and Document Number.')
            av=e.money(r['Accounted Value']); ev=e.money(r['Entered Value']); count+=1;net+=av
            seq=r['Document Seq Name']; source=r['Batch Source']; doc=r['Document Number']; dt=r['Invoice Date']
            gl=r.get('GL Date','')
            is_ccd=(source.casefold()=='receivables' and seq.upper().startswith('RAP')) or (source.casefold()!='receivables' and seq.upper() in ('RAPPSI','RAPPSC'))
            feeder=r.get('Feeder Ref No.','')
            if re.fullmatch(r'\d{10}',feeder) and gl and source.upper()=='RAPID':
                feeder_dates[feeder[:6],feeder[6:8]+'-'+feeder[8:],r['Cost Center'],ccy,r['Reconciliation Code']].add(gl)
            if source.casefold()=='receivables' and not is_ccd:
                row('Receivables','',doc,inv,'Receivables',ccy,ev,None,av,of,n,gl)
                continue
            if source=='Spreadsheet':
                row('Spreadsheet',r['Reconciliation Code'],doc,inv,source,ccy,ev,None,av,of,n,gl)
            if not is_ccd and source not in ('RAPID','Spreadsheet'):
                k=(inv,ccy,dt,source,r['Category'],doc,seq,gl)
                sums=manual.setdefault(k,[e.ZERO,e.ZERO,0,n]);sums[0]+=ev;sums[1]+=av;sums[2]+=1
            if is_ccd:
                targets[inv,ccy]=targets.get((inv,ccy),e.ZERO)+ev
                dates.setdefault((inv,ccy),set()).add(dt)
                parents[inv,ccy].append((doc,gl,n,ev,av,r.get('Currency Conv Rate','')))
        if not count: raise ValueError('No OF postings for this subnominal and period; not a zero balance.')
        for (inv,ccy,dt,source,cat,doc,seq,gl),(ev,av,n,first) in manual.items():
            row('Manual invoice','',doc,inv,source,ccy,ev,None,av,of,f'{first} (first of {n})' if n>1 else first,gl)
        c.execute('CREATE TEMP TABLE IF NOT EXISTS slp_seen(sig BLOB PRIMARY KEY, file INTEGER)');c.execute('DELETE FROM slp_seen')
        for role in ('SLP','Exchange IT'):
            try:
                for f in required(c,role,period,sub):
                    path=archive(home,f,used)
                    if role=='SLP':
                        feed=lines.slp_rows(path,sub) if lines else None
                        for n,r in e.rows(path,'SLP') if feed is None else feed:
                            if r['Account Code']!='17029-'+sub[1:] or r['JV Source'] in ('PGE Invoice','PGE Exchange Rate JV'): continue
                            sig=e.hashlib.sha256(json.dumps(r,sort_keys=True).encode()).digest()
                            seen=c.execute('SELECT file FROM slp_seen WHERE sig=?',(sig,)).fetchone()
                            if seen and seen[0]!=f['id']:
                                problem('SLP_OVERLAP',f['name'],f'Line {n} repeats another SLP file; consolidate or replace inputs.');continue
                            if not seen:c.execute('INSERT INTO slp_seen VALUES(?,?)',(sig,f['id']))
                            v=e.money(r['Amount in Default Currency']);parts=r['Other Reference'].split('-');doc=parts[1] if len(parts)>1 and parts[1].isdigit() else ''
                            tag=('Sale' if v>0 else 'Refund') if r['JV Source']=='PAX Level2' and v else 'Others'
                            key=tuple(r.get(k,'') for k in ('Reference No','Fin. Year','Cost Centre','Currency Code','Reco. Code'))
                            linked=feeder_dates.get(key,set())
                            row('SLP',doc,'','',tag,r['Currency Code'],e.money(r['Amount']),None,v,f,n,next(iter(linked)) if len(linked)==1 else '')
                    else:
                        for n,r in excel_rows(path,*AUX[role]):
                            if str(r['ACCCOD'] or '').strip()!='17029-'+sub[1:] or month(r['FTNDAT'])!=period: continue
                            kind=str(r['PROTYP'] or '').strip().upper();v=money(r['EXCAMT'])
                            if kind not in ('R','S'): problem('EXCHANGE_TAG',str(n),'Expected S or R in PROTYP.');continue
                            row('Exch docs-IT',str(r['DOCNUM'] or ''),'','','Refund' if kind=='R' else 'Sale','AED',None,None,-v if kind=='R' else v,f,n)
            except (ValueError,OSError) as err: problem('INPUT',role,str(err))
        if targets:
            all_ccd=inputs(c,'CCD');order=ordered(period,all_ccd);by_month=defaultdict(list)
            for f in all_ccd:
                if f['coverage'] in order: by_month[f['coverage']].append(f)
            for (inv,ccy),expected in targets.items():
                refs=parents[inv,ccy]; trace={}; action='Check the OF posting and uploaded CCD files, then rerun.'; code='CCD_ALLOCATION'
                try:
                    if not re.fullmatch(r'\d+R',inv): raise ValueError('OF Invoice Number is missing or is not in CCD reference format.')
                    if len(invoice_owners[inv,ccy])!=1: raise ValueError('Ambiguous OF subnominal for this invoice and currency.')
                    matches=picked_ccd(ccd.find,by_month,order,inv,ccy,expected,trace)
                    trace['found']=expected
                    used.update(f['id'] for _,f,_ in matches)
                    code='OF_CCD_RATE';action='Check Currency Conv Rate on the listed OF source lines, or upload the exchange rate file, then rerun.'
                    billed=[e.round2(r['billed']) for r,_,_ in matches]
                    rate,source,note=rates.choose(ccy,[r[5] for r in refs],billed,sum((r[4] for r in refs),e.ZERO),dates[inv,ccy],period,fx)
                    if note: issue((sub,period,RATE_NOTE,inv,f'{ccy}: {note}'))
                    code='CCD_ALLOCATION';action='Check the CCD payment references, then rerun.'
                    ids={(inv,ccy,r['identity']) for r,_,_ in matches}
                    if ids & claimed: raise ValueError('CCD payment already assigned in another scope in this batch.')
                    claimed.update(ids)
                    ofdocs=sorted({r[0] for r in refs if r[0]});gls=sorted({r[1] for r in refs if r[1]})
                    for (r,f,_),amount in zip(matches,billed):
                        row('CCD',r['doc'],', '.join(ofdocs),inv,r['tag'],r['charge_ccy'],e.round2(r['charge']),amount,e.round2(amount*rate),f,r['line'],', '.join(gls),ccy,rate,source)
                except ValueError as err:
                    problem(code,inv or refs[0][0],str(err))
                    found=trace.get('found')
                    if str(err).startswith('No official CCD match'):
                        next_month=order[2]
                        action=(f'Upload official CCD for {next_month} if it contains this invoice. ' if not by_month[next_month] else '')+'Upload the relevant official CCD file under its coverage month and rerun the original OF period.'
                    for doc,gl,n,ev,av,raw in refs:
                        unmatched((sub,period,inv,of['name'],str(n),doc,gl,ccy,ev,av,raw,expected,found,expected-found if found is not None else None,'; '.join(trace.get('coverage',[])),action,str(err)))
    except (ValueError,OSError) as err: problem('SCOPE_INPUT',sub,str(err))
    delta=total-net if count else None
    review=bool(delta and not errors and abs(delta)<=REVIEW_LIMIT)
    if delta: problem('OF_TIE_OUT',sub,f'Generated minus net OF AED: {delta}.')
    status='VARIANCE REVIEW' if review else 'BLOCKED' if errors else 'TIED TO OF (draft)'
    return (sub,period,status,count,nout,net if count else None,total,delta,errors,profile or '')


def activate(home,ident):
    with closing(e.db(home)) as c,c:
        f=c.execute('SELECT * FROM files WHERE id=? AND kind=\'official\'',(ident,)).fetchone()
        if not f or f['role']=='SLP' or c.execute('SELECT 1 FROM intake WHERE file=?',(ident,)).fetchone(): raise ValueError('Choose a legacy official OF, CCD or Exchange IT file ID. Scoped inputs use replacement instead.')
        c.execute('INSERT OR REPLACE INTO active_generation_input VALUES(?,?,?)',(f['role'],f['coverage'],ident))
        return f"Using {f['name']} for {f['role']} / {f['coverage']}."


def batch(home,selection,runid,allow_missing_slp_doc=False):
    """Generate the scopes into exception-runs/<runid>. The workspace is only read, apart from noting
    which files the run used, in one short save at the end, so other PCs can keep saving meanwhile."""
    sharing=datastore.sharing(home)
    if sharing:
        try: sharing.sync()
        except (OSError,sqlite3.OperationalError): pass  # this PC's copy is used; the save at the end needs the shared folder
    folder=datastore.area(home,'exception-runs')/runid; folder.mkdir(parents=True,exist_ok=False)
    claimed=set(); used=set(); summary=[]; samples=[]; problems=[]; missing=[]
    def sink(stream,preview,limit):
        def write(row):
            values=[str(v) if isinstance(v,Decimal) else v for v in row]
            stream.write(json.dumps(values,ensure_ascii=False)+'\n')
            if len(preview)<limit: preview.append(values)
        return write
    out=lambda name: datastore.write_run(folder,name)
    with closing(e.db(home)) as c, CcdLines(home) as ccd, line_store.open_lines(home) or nullcontext() as lines, out('detail.jsonl') as d, out('issues.jsonl') as i, out('ccd-unmatched.jsonl') as u:
        c.execute('BEGIN')  # one state of the inputs for the whole batch
        fx=rates.current(c)
        for sub,period in selection:
            row=generate(c,home,sub,period,PROFILE,sink(d,samples,200),sink(i,problems,200),claimed,sink(u,missing,200),allow_missing_slp_doc,lines,ccd,fx,used)
            summary.append([str(v) if isinstance(v,Decimal) else v for v in row])
        c.rollback()
    def remember():
        with closing(e.db(home)) as c,c:
            c.execute('BEGIN IMMEDIATE')
            marks=','.join('?'*len(used))
            if c.execute(f'SELECT 1 FROM intake WHERE removed=1 AND file IN ({marks}) LIMIT 1',tuple(used)).fetchone():
                raise ValueError('An input file was removed while this run was generated. Generate again.')
            c.executemany('INSERT OR IGNORE INTO source_use VALUES(?,?)',[(f,runid) for f in sorted(used)])
    if used:
        if sharing: sharing.run('Generate exceptions',remember)
        else: remember()
    with (folder/'summary.json').open('w',encoding='utf-8') as f: json.dump(summary,f)
    return dict(run=runid,summary=summary,detail=samples,issues=problems,unmatched=missing,unmatched_headers=UNMATCHED)

batch.saves_itself=True  # desktop.Bridge does not wrap it in one long shared save


def export(home,runid,dest,capacity=1048575):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    if not re.fullmatch(r'[0-9a-f]{32}',runid): raise ValueError('Invalid generation run ID.')
    folder=datastore.area(home,'exception-runs')/runid
    summary_path=folder/'summary.json'
    if not summary_path.is_file(): raise ValueError('Generate a batch before exporting.')
    b=Workbook(write_only=True)
    def literal(ws,x):
        cell=WriteOnlyCell(ws,value=x)
        if isinstance(x,str): cell.data_type='s'
        return cell
    def sheet(base,columns,records,numeric):
        def begin(page):
            ws=b.create_sheet(base if page==1 else f'{base} {page}');ws.freeze_panes='C2' if len(columns)>5 else 'A2'
            for j,h in enumerate(columns,1):
                ws.column_dimensions[get_column_letter(j)].width=min(52,max(16,len(h)+4,48 if h in ('Description','Source file') else 0))
            cells=[]
            for h in columns:
                cell=literal(ws,h); cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='193B55');cells.append(cell)
            ws.append(cells)
            return ws
        def finish(ws,lines): ws.auto_filter.ref=f'A1:{get_column_letter(len(columns))}{lines+1}'
        page=1; lines=0; ws=begin(page)
        for r in records:
            if lines==capacity:
                finish(ws,lines);page+=1;lines=0;ws=begin(page)
            cells=[]
            for j,v in enumerate(r):
                cell=literal(ws,Decimal(v) if j in numeric and v is not None else v)
                # Amounts show 2 decimals; exchange rates keep every decimal.
                if j in numeric: cell.number_format='0.00########' if 'Rate' in columns[j] else '#,##0.00;[Red](#,##0.00);0.00'
                cells.append(cell)
            ws.append(cells); lines+=1
        finish(ws,lines)
    def records(name):
        with datastore.open_text(datastore.run_file(folder,name),'utf-8') as f:
            for line in f: yield json.loads(line)
    sheet('Run Summary',SUMMARY,json.loads(summary_path.read_text(encoding='utf-8')),{5,6,7})
    sheet('Exception Detail',DETAIL,records('detail.jsonl'),{9,10,11,17})
    sheet('Issues',ISSUES,records('issues.jsonl'),set())
    if datastore.run_file(folder,'ccd-unmatched.jsonl').exists(): sheet('Unmatched CCD',UNMATCHED,records('ccd-unmatched.jsonl'),{8,9,11,12,13})
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent,suffix='.xlsx',delete=False) as f: temp=Path(f.name)
        b.save(temp);os.replace(temp,dest)
    finally:
        b.close()
        if temp: temp.unlink(missing_ok=True)
    return {'name':dest.name}
