import intake
from archive import aside, missing, spans, BACK
"""Generate document detail from archived originals, without mutating the pool."""
import json, re, sqlite3
from contextlib import closing, nullcontext
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
import engine as e
import datastore
import inputs as line_store
import linefiles
import manual_items
import rates
import report_style
import solutions

PROFILE='shared-append-v6'  # v6: exchange rate file used when the OF rate does not tie; older runs must be regenerated
REVIEW_LIMIT=Decimal('10.00')
DETAIL = ('Subnominal','Period','Type','Branch','Document Number','OF DOC','Invoice Number','Sale/Refund','Currency','Charged amount-final','Billed amount (signed)','Amount in Default Currency','Source file','Source coverage','Source line(s)','OF GL Date','CCD Billing Currency','Exchange Rate','Rate source')
SUMMARY = ('Subnominal','Period','Status','OF rows','Detail rows','Net OF Accounted Value (AED)','Generated AED','Generated minus OF (AED)','Blocking checks','Profile')
ISSUES = ('Subnominal','Period','Issue','Reference','Description')


def excel_rows(path, sheet, fields, also=()):
    # also: columns that may be missing; their cells are None then.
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
            positions={f:header.index(f) for f in (*fields,*(f for f in also if header.count(f)==1))}
            for i,line in enumerate(it,2):
                if any(x is not None for x in line):
                    yield i,dict.fromkeys(also)|{f:line[j] if j<len(line) else None for f,j in positions.items()}
        finally: book.close()

EXCHANGE=('PROTYP','DOCNUM','EXCAMT','ACCCOD','FTNDAT')
AUX={'Exchange IT':('Select slpmoptrn',EXCHANGE)}
EXCHANGE_REF='EXCFTNNUM'  # of an Exchange IT line: the Reference No of the PGE Invoice line in SLP it belongs to


def ref_key(x):
    """A reference number as SLP and the Exchange IT file both have it: 010109 and 10109 are the same."""
    if isinstance(x,float) and x==int(x): x=int(x)
    return str('' if x is None else x).strip().upper().lstrip('0')


def money(x):
    if x is None: raise ValueError('Missing amount')
    return e.money(format(Decimal(str(x)), 'f') if isinstance(x,(int,float,Decimal)) else str(x))


def month(x):
    if isinstance(x,(date,datetime)): return x.strftime('%Y-%m')
    v=str(x or '').strip()
    try: return e.period_key(v)
    except ValueError: return e.ccd_process_date(v)[:7]


def archive(home,f,used):
    p=datastore.stored(home,'objects', f['sha'])
    if not p.is_file(): raise ValueError(f"Archived original missing: {f['name']}")
    used.add(f['id'])
    return p


def inputs(c,role,period=None,sub=None,kind='official'):
    result=[]
    for row in intake.records(c,role,kind):
        months,mode,subs=intake.record(row)
        if row['removed'] or (period and period not in months) or (sub and not intake.matches(mode,subs,sub)):continue
        if not row['months'] and role!='SLP':
            chosen=c.execute('SELECT file FROM active_generation_input WHERE role=? AND period=?',(role,row['coverage'])).fetchone()
            if chosen and chosen[0]!=row['id']:continue
        result.append(row)
    return sorted(result,key=lambda f:(f['coverage'],f['id']))


def ccd_files(c,interim=False):
    """The official CCD of each month with the differences loaded on it (ccd_diff.py): parts holds the uploads
    whose lines count together. interim: also the interim file of a month without an official one."""
    files=inputs(c,'CCD')
    if interim:
        have={f['coverage'] for f in files}
        files+=[f for f in inputs(c,'CCD',kind='interim') if f['coverage'] not in have]
    parts=defaultdict(list)
    for d in intake.differences(c): parts[d['base']].append(dict(d))
    return [dict(f,parts=[dict(f),*parts[f['id']]]) for f in files]


def required(c,role,p,sub=None):
    ff=inputs(c,role,p,sub)
    if not ff and role=='Exchange IT' and sub:
        for r in intake.records(c,role,'official'):
            months,mode,subs=intake.record(r)
            if r['months'] and not r['removed'] and p in months and not intake.matches(mode,subs,sub):
                return [] # Explicitly scoped out; the OF tie-out still applies.
    if not ff: raise ValueError(missing(c,role,p) or f'Upload official {role} for {sub or "all"} / {p}.')
    if role!='SLP' and len(ff)!=1: raise ValueError(f'Multiple official {role} files apply to {p}; resolve the overlap in Input Centre.')
    return ff


class CcdLines:
    """The CCD lines generation matches, taken from the line files into a temporary table on a connection of their own.

    An upload is read only when an invoice needs its month, so on a shared workspace a PC loads the files of
    the months it needs instead of every CCD file ever registered. expect() names the invoices that will be
    looked up; then only their lines are taken. Without it, all lines of an upload are.
    """
    def __init__(self,home):
        self.home=home; self._c=None; self._files=linefiles.Lines(home); self._ready=set(); self._wanted=None

    def close(self):
        self._files.close()
        if self._c is not None: self._c.close(); self._c=None

    def expect(self,invoices):
        """The (invoice, currency) pairs the next calls of find() ask for."""
        self._wanted=sorted({inv for inv,_ in invoices}); self._ready=set()
        if self._c is not None: linefiles.clear(self._c,'ccd')

    def __enter__(self): return self
    def __exit__(self,*exc): self.close()

    def find(self,inv,ccy,f):
        """The lines of an invoice in a file of ccd_files(), or in one upload. A line that one of the parts replaced is left out."""
        parts=parts_of(f); ids=[p['id'] for p in parts]
        if self._c is None:
            self._c=datastore.connect(self.home,'inputs',readonly=True)
            self._c.execute('PRAGMA query_only=OFF')  # for the temporary table; the file is opened read-only
        lack=[i for i in ids if i not in self._ready]
        if lack:
            found,args=('',()) if self._wanted is None else linefiles.TABLES['ccd'].among('invoice',self._wanted)
            self._files.fetch(self._c,'ccd',uploads=lack,where=found,args=args)
            self._ready.update(lack)
        # By invoice: left to itself, SQLite may read all lines of the file for each one.
        sql='SELECT file_id,line,doc,amount AS billed,charge,tag,charge_ccy,identity FROM ccd INDEXED BY tmp_ccd_0 WHERE invoice=? AND currency=? AND file_id'
        if len(ids)==1: found=self._c.execute(sql+'=? ORDER BY line',(inv,ccy,*ids)).fetchall()
        else:
            marks=','.join('?'*len(ids))
            found=self._c.execute(sql+f' IN ({marks}) AND NOT EXISTS(SELECT 1 FROM ccd_replaced x WHERE x.old_file=ccd.file_id AND x.old_line=ccd.line AND x.file IN ({marks})) ORDER BY file_id,line',(inv,ccy,*ids,*ids)).fetchall()
        for r in found:
            if r['identity'] is None: raise ValueError(f"{next(p['name'] for p in parts if p['id']==r['file_id'])} line {r['line']}: the CCD4009 payment identity or charge amount is missing or invalid.")
        return found


def parts_of(f):
    return f['parts'] if 'parts' in f.keys() else [f]


def ordered(period,files):
    y,m=map(int,period.split('-')); i=y*12+m-1
    def fmt(j): return f'{j//12:04d}-{j%12+1:02d}'
    near=[period,fmt(i-1),fmt(i+1)]
    months={f['coverage'] for f in files}
    return near+sorted((m for m in months if m<near[1]),reverse=True)+sorted(m for m in months if m>near[2])


# What OF booked against what the draft holds, for a scope that does not tie; the last column adds up to the difference.
BRIDGE=('Subnominal','Period','Where','Reference','OF DOC','Currency','OF AED','Generated AED','Generated minus OF (AED)')
UNMATCHED=('Subnominal','Period','Invoice Number','OF file','OF line','OF DOC','OF GL Date','Currency','OF line entered','OF line AED','OF rate (raw)','Invoice expected','CCD billed found','Still required','Coverage checked','Next action','Reason')


ASIDE='In the archive, not searched: '  # in the coverage checked for an invoice, before the months


def picked_ccd(find,by_month,order,inv,ccy,expected,trace=None):
    """The CCD lines that make up an invoice: [(line, its file, (billed, charge, type, currency of the charge), amounts at 2 decimals)]."""
    combined={}; total=e.ZERO
    trace=trace if trace is not None else {}
    trace.update(coverage=[],found=None)
    for period in order:
        group=by_month[period]
        if not group:
            trace['coverage'].append(f'{period}: not uploaded')
            continue
        note=', interim file' if group[0]['kind']=='interim' else ''
        hits=[]
        for f in group:
            found=find(inv,ccy,f)
            if found: hits.append((f,found))
        if not hits:
            trace['coverage'].append(f'{period}: no matching rows{note}')
            continue
        trace['coverage'].append(f'{period}: candidate rows')
        if len(hits)>1: raise ValueError(f'Multiple official files contain the invoice in {period}. Choose one active version.')
        f,rr=hits[0]; local={}; owner={p['id']:p for p in parts_of(f)}
        for r in rr:
            k=r['identity']; payload=(e.round2(r['billed']),e.round2(r['charge']),r['tag'],r['charge_ccy'])
            if k in local: raise ValueError(f'Repeated CCD payment identity within {period}; not allocating automatically.')
            local[k]=(r,owner.get(r['file_id'],f),payload)
            if k in combined and combined[k][2]!=payload: raise ValueError(f'CCD payment identity has conflicting values in {period}.')
        standalone=sum((a[2][0] for a in local.values()),e.ZERO)
        for k,v in local.items():
            if k not in combined: combined[k]=v; total+=v[2][0]
        trace['found']=total
        trace['coverage'][-1]=f'{period}: {len(local)} rows, signed {standalone}{note}'
        if standalone==expected and total==expected and set(local)!=set(combined):
            raise ValueError(f'Ambiguous standalone and cumulative CCD tie in {period}.')
        if standalone==expected: return list(local.values())
        if total==expected: return list(combined.values())
    trace['found']=total
    raise ValueError(f'No CCD match for signed OF entered {expected} {ccy}; cumulative candidate {total}.')


def scopes(subs,periods):
    ss=sorted({e.normalize_sub(s) for s in re.split(r'[,;\s]+',subs.strip()) if s})
    pp=sorted({e.period_key(s) for s in re.split(r'[,;\s]+',periods.strip()) if s})
    if not ss or not pp or len(ss)*len(pp)>120: raise ValueError('Select 1 to 120 subnominal/period combinations.')
    return [(s,p) for p in pp for s in ss]


SLP_PLACEHOLDER='123456789'
SLP_PLACEHOLDER_TYPE='SLP (missing document)'
SLP_PLACEHOLDER_WARNING='SLP_DOCUMENT_PLACEHOLDER'
RATE_NOTE='EXCHANGE_RATE'
TAKEN_NOTE='TAKEN_FROM_OF'; REPEAT_NOTE='SLP_REPEAT_LEFT_OUT'; ZERO_NOTE='NO_MOVEMENT'; MANUAL_NOTE='MANUAL_UPLOAD'; INTERIM_NOTE='INTERIM_CCD'
NOTES=(SLP_PLACEHOLDER_WARNING,RATE_NOTE,TAKEN_NOTE,REPEAT_NOTE,ZERO_NOTE,MANUAL_NOTE,INTERIM_NOTE)  # listed with the issues, but they do not block a release
CCD_FROM_OF='CCD (taken from OF)'; SLP_FROM_OF='SLP (taken from OF)'
# Solutions a user may choose when a draft is blocked (solutions.py offers them); each use is a note of the run.
#   placeholder  SLP lines without a document show 123456789
#   ccd          an invoice without a CCD match is one line with the amounts OF booked, waiting for its breakup
#   of-lines     each SLP reference that does not agree with OF gets one line with the OF difference
#   repeats      SLP lines that repeat another SLP file stay left out
#   zero         a scope without a posting in the OF file is a month with no movement
#   interim      invoices are also looked up in the interim CCD of a month without an official one
TREATMENTS=('placeholder','ccd','of-lines','repeats','zero','interim')


def slp_key(r):
    return r.get('Reference No',''),r.get('Fin. Year',''),r.get('Cost Centre',''),r.get('Currency Code',''),r.get('Reco. Code','')


def by_reference(keys):
    """{reference number: its SLP references}: the Exchange IT file has the number only."""
    out=defaultdict(set)
    for k in keys: out[ref_key(k[0])].add(k)
    return out


def invoice_references(c,home,sub,period,lines,used):
    """The references of the SLP lines with JV Source PGE Invoice, which the Exchange IT file breaks up into documents."""
    out=set()
    try:
        for f in required(c,'SLP',period,sub):
            path=archive(home,f,used); feed=lines.slp_invoices(path,sub) if lines else None
            out.update(slp_key(r) for _,r in (e.rows(path,'SLP') if feed is None else feed) if r['Account Code']=='17029-'+sub[1:] and r['JV Source']=='PGE Invoice')
    except (ValueError,OSError): pass  # the draft says what is wrong with the file
    return out


def generate(c,home,sub,period,profile,emit,issue,claimed,unmatched=lambda row: None,allow_missing_slp_doc=False,lines=None,ccd=None,fx=None,used=None,treat=(),bridge=lambda row: None,credit=False,differences=None):
    # treat: the TREATMENTS chosen. bridge: takes the BRIDGE rows of a scope that does not tie.
    # lines: an inputs.Lines for the Parquet route; None reads the OF and SLP originals. ccd: a CcdLines.
    # fx: exchange rates by (currency, month). used: collects the ids of the files read. credit: a credit subnominal
    # (sides.py): OF has all of it, as Receivables and Spreadsheet postings, so no other file is needed or read.
    # differences: a rates.Differences, which also says which rate converts the invoices.
    if used is None: used=set()
    if fx is None: fx=rates.current(c)
    if differences is None: differences=rates.Differences('differ')
    if ccd is None:
        with CcdLines(home) as ccd: return generate(c,home,sub,period,profile,emit,issue,claimed,unmatched,allow_missing_slp_doc,lines,ccd,fx,used,treat,bridge,credit,differences)
    count=0; net=e.ZERO; total=e.ZERO; nout=0; errors=0; zero=False
    allow_missing_slp_doc=allow_missing_slp_doc is True or 'placeholder' in treat; from_of='of-lines' in treat
    booked={}; covered=defaultdict(lambda:[e.ZERO,e.ZERO]); ccd_booked=ccd_made=exchange=e.ZERO; by_ref=defaultdict(lambda:e.ZERO)  # OF RAPID postings and SLP lines by reference
    def problem(code,ref,description):
        nonlocal errors
        errors+=1;issue((sub,period,code,ref,description))
    def unexplained(keys):
        # What OF booked for these references and the SLP lines do not explain.
        return sum(((booked[k][1] if k in booked else e.ZERO)-(covered[k][1] if k in covered else e.ZERO) for k in keys),e.ZERO)
    def row(branch,doc,ofdoc,inv,tag,ccy,charge,billed,aed,f,line,gl_date='',billing_ccy='',rate=None,rate_source='',kind=''):
        nonlocal total,nout
        manual=kind==manual_items.KIND  # without a ticket it waits for its documents, as a receivable does
        slp_fallback=branch=='SLP' and not doc and not ofdoc and allow_missing_slp_doc and not manual
        if slp_fallback:
            doc=SLP_PLACEHOLDER
            issue((sub,period,SLP_PLACEHOLDER_WARNING,f['name'],f'Line {line}: missing SLP document; {doc} is a display placeholder only.'))
        elif not doc and not ofdoc and branch!='Receivables' and not manual: problem('MISSING_DOCUMENT',f['name'],f'Line {line} has no document reference.')
        total+=aed;nout+=1
        emit((sub,period,kind or SLP_PLACEHOLDER_TYPE if kind or slp_fallback else 'SLP' if branch in ('Manual invoice','Spreadsheet') else branch,branch,doc,ofdoc,inv,tag,ccy,charge,billed,aed,f['name'],f['coverage'],str(line),gl_date,billing_ccy,rate,rate_source))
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
            is_ccd=not credit and ((source.casefold()=='receivables' and seq.upper().startswith('RAP')) or (source.casefold()!='receivables' and seq.upper() in ('RAPPSI','RAPPSC')))
            feeder=r.get('Feeder Ref No.','')
            if credit and source=='RAPID':  # not usual there: each posting is a line, as OF has it
                row('OF posting','',doc or feeder or f'OF line {n}',inv,'Others',ccy,ev,None,av,of,n,gl,kind='OF posting')
                continue
            if source=='RAPID' and not is_ccd:
                key=(feeder[:6],feeder[6:8]+'-'+feeder[8:],r['Cost Center'],ccy,r['Reconciliation Code']) if re.fullmatch(r'\d{10}',feeder) else (feeder,'',r['Cost Center'],ccy,r['Reconciliation Code'])
                b=booked.setdefault(key,[e.ZERO,e.ZERO,[],[],[]]);b[0]+=ev;b[1]+=av;b[2].append(n)
                if doc and doc not in b[3]:b[3].append(doc)
                if gl and gl not in b[4]:b[4].append(gl)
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
        if not count:
            if 'zero' not in treat: raise ValueError('No OF postings for this subnominal and period; not a zero balance.')
            zero=True;issue((sub,period,ZERO_NOTE,of['name'],'The OF file of this month has no posting for this subnominal; taken as a month without movement.'))
        for (inv,ccy,dt,source,cat,doc,seq,gl),(ev,av,n,first) in manual.items():
            row('Manual invoice','',doc,inv,source,ccy,ev,None,av,of,f'{first} (first of {n})' if n>1 else first,gl)
        c.execute('CREATE TEMP TABLE IF NOT EXISTS slp_seen(sig BLOB PRIMARY KEY, file INTEGER)');c.execute('DELETE FROM slp_seen')
        jv={'PGE Invoice':set(),'PGE Exchange Rate JV':set()}; held=[]  # with of-lines: the references of these lines, and the Exchange IT lines until they are checked against them
        def told(code,ref,text):
            if code=='INPUT' and zero: return  # a month without movement needs no other file
            if from_of: issue((sub,period,TAKEN_NOTE,ref,text+' The OF postings were used instead.'))
            else: problem(code,ref,text)
        for role in () if credit else ('SLP','Exchange IT'):
            try:
                files=required(c,role,period,sub)
                for f in files:
                    path=archive(home,f,used)
                    if role=='SLP':
                        feed=lines.slp_rows(path,sub) if lines and not from_of else None
                        for n,r in e.rows(path,'SLP') if feed is None else feed:
                            if r['Account Code']!='17029-'+sub[1:]: continue
                            if r['JV Source'] in jv:
                                if from_of: jv[r['JV Source']].add(slp_key(r))
                                continue
                            if len(files)>1:  # a line may repeat one of another file
                                sig=e.hashlib.sha256(e.record(r).encode()).digest()
                                seen=c.execute('SELECT file FROM slp_seen WHERE sig=?',(sig,)).fetchone()
                                if seen and seen[0]!=f['id']:
                                    text=f'Line {n} repeats another SLP file'
                                    if 'repeats' in treat or from_of: issue((sub,period,REPEAT_NOTE,f['name'],text+' and was left out.'))
                                    else: problem('SLP_OVERLAP',f['name'],text+'; consolidate or replace inputs.')
                                    continue
                                if not seen:c.execute('INSERT INTO slp_seen VALUES(?,?)',(sig,f['id']))
                            v=e.money(r['Amount in Default Currency']);parts=r['Other Reference'].split('-');doc=parts[1] if len(parts)>1 and parts[1].isdigit() else ''
                            tag=('Sale' if v>0 else 'Refund') if r['JV Source']=='PAX Level2' and v else 'Others'
                            key=slp_key(r); fc=e.money(r['Amount'])
                            linked=feeder_dates.get(key,set())
                            if manual_items.named(r): row('SLP',doc,'' if doc else manual_items.told(r),manual_items.reference(r),tag,r['Currency Code'],fc,None,v,f,n,next(iter(linked)) if len(linked)==1 else '',kind=manual_items.KIND)
                            else: row('SLP',doc,'','',tag,r['Currency Code'],fc,None,v,f,n,next(iter(linked)) if len(linked)==1 else '')
                            s=covered[key]; s[0]+=fc; s[1]+=v
                    else:
                        for n,r in excel_rows(path,*AUX[role],(EXCHANGE_REF,)):
                            if str(r['ACCCOD'] or '').strip()!='17029-'+sub[1:] or month(r['FTNDAT'])!=period: continue
                            kind=str(r['PROTYP'] or '').strip().upper();v=money(r['EXCAMT'])
                            if kind not in ('R','S'): told('EXCHANGE_TAG',str(n),'Expected S or R in PROTYP.');continue
                            v=-v if kind=='R' else v; exchange+=v; by_ref[ref_key(r[EXCHANGE_REF])]+=v
                            line=('Exch docs-IT',str(r['DOCNUM'] or ''),'','','Refund' if kind=='R' else 'Sale','AED',None,None,v,f,n)
                            if from_of: held.append((ref_key(r[EXCHANGE_REF]),line))
                            else: row(*line)
            except (ValueError,OSError) as err: told('INPUT',role,str(err))
        if from_of and not credit:
            explained=set()
            if held:  # the file is the breakup of the PGE Invoice lines
                invoices,rate_jv=jv.values()
                agreed=next((some for some in (invoices,rate_jv,invoices|rate_jv) if unexplained(some)==exchange),None)
                if agreed is not None:
                    explained=agreed
                    for _,line in held: row(*line)
                else:  # what agrees by reference stays; the OF postings are used for the other references
                    groups=by_reference(invoices); fine={ref for ref,keys in groups.items() if ref and unexplained(keys)==by_ref.get(ref,e.ZERO)}
                    explained={k for ref in fine for k in groups[ref]}
                    for ref,line in held:
                        if ref in fine: row(*line)
                    left=len({ref for ref,_ in held}-fine)
                    issue((sub,period,TAKEN_NOTE,'Exchange IT',f'{left:,} of {len({ref for ref,_ in held}):,} references of the file do not agree with what OF has for the PGE Invoice lines of SLP, so the OF postings were used for them.' if fine else
                           'The file does not agree with what OF has for the PGE Invoice lines of SLP, so the OF postings were used.'))
                    by_ref={ref:v for ref,v in by_ref.items() if ref in fine}; exchange=sum(by_ref.values(),e.ZERO)
            taken=[0,e.ZERO]
            for key in sorted(set(booked)|set(covered)):
                if key in explained: continue
                ev,av,at,docs,gls=booked.get(key,(e.ZERO,e.ZERO,[],[],[])); fc,aed=covered.get(key,(e.ZERO,e.ZERO))
                if av==aed: continue
                ref='/'.join(x for x in key[:2] if x)
                row('SLP','',', '.join(docs) or ref or 'SLP reference missing','','Others',key[3],ev-fc,None,av-aed,of,(f'{at[0]} (first of {len(at)})' if len(at)>1 else at[0]) if at else '',gls[0] if len(gls)==1 else '',kind=SLP_FROM_OF)
                covered[key][0]+=ev-fc; covered[key][1]+=av-aed; taken[0]+=1; taken[1]+=av-aed
            if taken[0]: issue((sub,period,TAKEN_NOTE,'SLP',f'{taken[0]:,} SLP reference(s) did not agree with OF; one line each for the difference, AED {taken[1]:,.2f} in all.'))
        if targets:
            all_ccd=ccd_files(c,interim='interim' in treat);order=ordered(period,all_ccd);by_month=defaultdict(list)
            for f in all_ccd:
                if f['coverage'] in order: by_month[f['coverage']].append(f)
            together={p['id']:f for f in all_ccd for p in f['parts']}; interim=defaultdict(set)  # upload -> its month's file; interim file -> invoices found in it
            waiting=set() if 'interim' in treat else {f['coverage'] for f in inputs(c,'CCD',kind='interim')}; away=aside(c,'CCD')
            ccd.expect(targets)
            for (inv,ccy),expected in targets.items():
                refs=parents[inv,ccy]; trace={}; ccd_booked+=(posted:=sum((r[4] for r in refs),e.ZERO)); action='Check the OF posting and uploaded CCD files, then rerun.'; code='CCD_ALLOCATION'
                try:
                    if not re.fullmatch(r'\d+R',inv): raise ValueError('OF Invoice Number is missing or is not in CCD reference format.')
                    if len(invoice_owners[inv,ccy])!=1: raise ValueError('Ambiguous OF subnominal for this invoice and currency.')
                    matches=picked_ccd(ccd.find,by_month,order,inv,ccy,expected,trace)
                    trace['found']=expected
                    for whole in {together[f['id']]['id']:together[f['id']] for _,f,_ in matches}.values():
                        used.update(p['id'] for p in whole['parts'])
                        if whole['kind']=='interim': interim[whole['coverage'],whole['name']].add((inv,ccy))
                    ids={(inv,ccy,r['identity']) for r,_,_ in matches}
                    if ids & claimed: action='Check the CCD payment references, then rerun.';raise ValueError('CCD payment already assigned in another scope in this batch.')
                    ofdocs=sorted({r[0] for r in refs if r[0]});gls=sorted({r[1] for r in refs if r[1]})
                    ofdocs,gls=', '.join(ofdocs),', '.join(gls)
                    code='OF_CCD_RATE';action='Check Currency Conv Rate on the listed OF source lines, or upload the exchange rate file, then rerun.'
                    weighed=rates.weigh(ccy,[r[5] for r in refs],[x[2][0] for x in matches],posted,dates[inv,ccy],period,fx)
                    if ccy!='AED': differences.add(sub,period,inv,ofdocs,expected,weighed)
                    rate,source,note,_=rates.pick(weighed,differences.way)
                    if note: issue((sub,period,RATE_NOTE,inv,f'{ccy}: {note}'))
                    claimed.update(ids)
                    for r,f,(amount,charge,_,_) in matches:
                        aed=e.round2(amount*rate); ccd_made+=aed
                        row('CCD',r['doc'],ofdocs,inv,r['tag'],r['charge_ccy'],charge,amount,aed,f,r['line'],gls,ccy,rate,source)
                except ValueError as err:
                    take='ccd' in treat
                    if take:
                        issue((sub,period,TAKEN_NOTE,inv or refs[0][0],f'{err} One line with the amounts OF booked was added; it waits for its breakup into documents.'))
                        docs=sorted({r[0] for r in refs if r[0]});gls=sorted({r[1] for r in refs if r[1]})
                        row('Receivables','',', '.join(docs),inv,'Receivables',ccy,expected,None,posted,of,f'{refs[0][2]} (first of {len(refs)})' if len(refs)>1 else refs[0][2],', '.join(gls),kind=CCD_FROM_OF)
                        ccd_made+=posted
                    else: problem(code,inv or refs[0][0],str(err))
                    found=trace.get('found')
                    if str(err).startswith('No CCD match'):
                        next_month=order[2]
                        action=(f'Upload official CCD for {next_month} if it contains this invoice. ' if not by_month[next_month] and next_month not in away else '')+'Upload the relevant official CCD file under its coverage month, or a CCD difference when a newer file of a loaded month exists, and rerun the original OF period.'
                    if waiting: trace['coverage']=[f'{x}, interim file loaded' if x[9:]=='not uploaded' and x[:7] in waiting else x for x in trace.get('coverage',[])]
                    if away and code=='CCD_ALLOCATION': trace['coverage']=[f'{x[:7]}: in the archive' if x[9:]=='not uploaded' and x[:7] in away else x for x in trace.get('coverage',[])]+[ASIDE+spans(away)]
                    if take: action='Taken from OF as one line. When the CCD file is loaded, use Pending AR > Break up from CCD.'
                    for doc,gl,n,ev,av,raw in refs:
                        unmatched((sub,period,inv,of['name'],str(n),doc,gl,ccy,ev,av,raw,expected,found,expected-found if found is not None else None,'; '.join(trace.get('coverage',[])),action,str(err)))
            if differences.way=='file':
                for (s,p,ccy,m),n in sorted(differences.lacking.items()):
                    if (s,p)==(sub,period): issue((sub,period,RATE_NOTE,ccy,f'No exchange rate is uploaded for {ccy} {m}. The OF rate was used for {n:,} invoice(s).'))
            for (coverage,name),found in sorted(interim.items()): issue((sub,period,INTERIM_NOTE,name,f'{len(found):,} invoice(s) matched with the interim CCD of {coverage}, which has no official file yet.'))
    except (ValueError,OSError) as err: problem('SCOPE_INPUT',sub,str(err))
    delta=total-net if count or zero else None
    if delta:
        invoices=invoice_references(c,home,sub,period,lines,used)
        for key in sorted((set(booked)|set(covered))-invoices):
            b=booked.get(key); made=covered[key][1] if key in covered else e.ZERO; was=b[1] if b else e.ZERO
            if was!=made: bridge((sub,period,'SLP reference in both' if b and key in covered else 'SLP reference only in OF' if b else 'SLP reference only in SLP','/'.join(x for x in key[:2] if x),', '.join(b[3]) if b else '',key[3],was,made,made-was))
        if any(by_ref) and invoices:  # the file names the references
            groups=by_reference(invoices)
            for ref in sorted(set(groups)|{k for k,v in by_ref.items() if v}):
                keys=groups.get(ref,set()); was=unexplained(keys); made=by_ref.get(ref,e.ZERO)
                if was!=made: bridge((sub,period,'Exchange IT file' if keys else 'Exchange IT file, not in SLP',', '.join(sorted({'/'.join(x for x in k[:2] if x) for k in keys})) or ref or 'without EXCFTNNUM',', '.join(dict.fromkeys(d for k in sorted(keys) if k in booked for d in booked[k][3])),'AED',was,made,made-was))
        else:
            was=unexplained(invoices)
            if was!=exchange: bridge((sub,period,'Exchange IT file','PGE Invoice' if invoices else '','','AED',was,exchange,exchange-was))
        if ccd_booked!=ccd_made: bridge((sub,period,'CCD invoices','','','',ccd_booked,ccd_made,ccd_made-ccd_booked))
        rest=delta-(sum((x[1] for x in covered.values()),e.ZERO)-sum((x[1] for x in booked.values()),e.ZERO)+exchange+ccd_made-ccd_booked)
        if rest: bridge((sub,period,'Other','','','',e.ZERO,rest,rest))
    review=bool(delta and not errors and abs(delta)<=REVIEW_LIMIT)
    if delta: problem('OF_TIE_OUT',sub,f'Generated minus net OF AED: {delta}.')
    status='VARIANCE REVIEW' if review else 'BLOCKED' if errors else 'TIED TO OF (draft)'
    return (sub,period,status,count,nout,net if count or zero else None,total,delta,errors,profile or '')


def activate(home,ident):
    with closing(e.db(home)) as c,c:
        f=c.execute('SELECT * FROM files WHERE id=? AND kind=\'official\'',(ident,)).fetchone()
        if not f or f['role']=='SLP' or c.execute('SELECT 1 FROM intake WHERE file=?',(ident,)).fetchone(): raise ValueError('Choose a legacy official OF, CCD or Exchange IT file ID. Scoped inputs use replacement instead.')
        if c.execute('SELECT 1 FROM intake_archive WHERE file=?',(ident,)).fetchone(): raise ValueError('This file is in the archive. '+BACK)
        c.execute('INSERT OR REPLACE INTO active_generation_input VALUES(?,?,?)',(f['role'],f['coverage'],ident))
        return f"Using {f['name']} for {f['role']} / {f['coverage']}."


def credit_subs(home):
    """The credit subnominals of a workspace."""
    import pool,sides
    with closing(pool.db(home)) as c: return frozenset(sides.credits(c))


def batch(home,selection,runid,allow_missing_slp_doc=False,treat=(),way='differ'):
    """Generate the scopes into exception-runs/<runid>. The workspace is only read, apart from noting
    which files the run used, in one short save at the end, so other PCs can keep saving meanwhile.
    treat: the TREATMENTS the user chose for the issues of an earlier draft. way: which exchange rate converts the invoices (rates.WAYS)."""
    treat=frozenset(treat)
    if not treat<=set(TREATMENTS): raise ValueError('Choose a listed solution.')
    differences=rates.Differences(way)
    sharing=datastore.sharing(home)
    if sharing:
        try: sharing.sync()
        except (OSError,sqlite3.OperationalError): pass  # this PC's copy is used; the save at the end needs the shared folder
    folder=datastore.area(home,'exception-runs')/runid; folder.mkdir(parents=True,exist_ok=False)
    claimed=set(); used=set(); summary=[]; samples=[]; problems=[]; missing=[]; bridged=[]; seen=solutions.Tally()
    def sink(stream,preview,limit):
        def write(row):
            values=[str(v) if isinstance(v,Decimal) else v for v in row]
            stream.write(e.line(values)+'\n')
            if len(preview)<limit: preview.append(values)
        return write
    out=lambda name: datastore.write_run(folder,name)
    with closing(e.db(home)) as c, CcdLines(home) as ccd, line_store.open_lines(home) or nullcontext() as lines, out('detail.jsonl') as d, out('issues.jsonl') as i, out('ccd-unmatched.jsonl') as u, out('differences.jsonl') as b, out('exchange.jsonl') as x:
        c.execute('BEGIN')  # one state of the inputs for the whole batch
        fx=rates.current(c); credits=credit_subs(home); differences.write=sink(x,[],0)
        for sub,period in selection:
            write,lack=sink(i,problems,200),sink(u,missing,200)
            row=generate(c,home,sub,period,PROFILE,sink(d,samples,200),lambda r:(write(r),seen.issue(r)),claimed,lambda r:(lack(r),seen.unmatched(r)),allow_missing_slp_doc,lines,ccd,fx,used,treat,sink(b,bridged,200),sub in credits,differences)
            seen.exchange[sub,period]=way,differences.of(sub,period)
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
    told=differences.told()
    if told:
        with (folder/'exchange.json').open('w',encoding='utf-8') as f: json.dump({k:v for k,v in told.items() if k!='rows'},f)
    with (folder/'summary.json').open('w',encoding='utf-8') as f: json.dump(summary,f)
    return dict(run=runid,summary=summary,detail=samples,issues=problems,unmatched=missing,unmatched_headers=UNMATCHED,
                differences=bridged,difference_headers=BRIDGE,advice=seen.advice(summary,treat|({'placeholder'} if allow_missing_slp_doc else set())),treat=sorted(treat),way=way,exchange=told)

batch.saves_itself=True  # desktop.Bridge does not wrap it in one long shared save


def export(home,runid,dest,capacity=1048575):
    if not re.fullmatch(r'[0-9a-f]{32}',runid): raise ValueError('Invalid generation run ID.')
    folder=datastore.area(home,'exception-runs')/runid
    summary_path=folder/'summary.json'
    if not summary_path.is_file(): raise ValueError('Generate a batch before exporting.')
    def records(name):
        with datastore.open_text(datastore.run_file(folder,name),'utf-8') as f:
            for line in f: yield json.loads(line)
    summary=json.loads(summary_path.read_text(encoding='utf-8'))
    span=lambda k:', '.join(sorted({r[k] for r in summary}))
    told=folder/'exchange.json'; told=json.loads(told.read_text(encoding='utf-8')) if told.is_file() else None
    with report_style.Book(dest,'Generated Exceptions',[('Subnominals',span(0)),('Periods',span(1)),*([('Exchange rates',rates.WAYS[told['way']])] if told else []),('Run',runid)]) as b:
        b.sheet('Run Summary',SUMMARY,summary,(5,6,7),capacity=capacity)
        b.sheet('Exception Detail',DETAIL+(('Comment','Final remarks','Notes') if (folder/'manual.json').is_file() else ()),records('detail.jsonl'),(9,10,11,17),freeze=2,capacity=capacity)
        b.sheet('Issues',ISSUES,records('issues.jsonl'),capacity=capacity)
        if datastore.run_file(folder,'ccd-unmatched.jsonl').exists(): b.sheet('Unmatched CCD',UNMATCHED,records('ccd-unmatched.jsonl'),(8,9,11,12,13),capacity=capacity)
        gap=datastore.run_file(folder,'differences.jsonl').exists() and list(records('differences.jsonl'))
        if gap: b.sheet('Differences',BRIDGE,gap,(6,7,8),capacity=capacity)
        if told:
            b.sheet('Exchange by currency',told['by_headers'],told['by'],tuple(range(4,4+len(rates.WAYS))),capacity=capacity)
            if told['count']: b.sheet('Exchange differences',rates.Differences.HEAD,records('exchange.jsonl'),rates.Differences.MONEY,capacity=capacity)
    return {'name':dest.name}
