"""Native desktop workbook contract for opening balances."""
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile
import hashlib
import os

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import engine as e

HEADERS=('Document Number','Invoice Number','OF DOC','Currency','Entered Value','Accounted Value (AED)','Branch','OF GL Date')
EXTRA=('Sale / Refund','Comment','Remarks','Notes','Line ID')
LABELS=('Subnominal','Cutover month','Independent OF closing (AED)')
KEYS=('sub','period','closing')


def opening_amount(value):
    # Opening files can contain historical values beyond the OF feed limit.
    # Strip only redundant zeros; never round an imported financial value.
    from decimal import Decimal
    import re
    value=str(value).strip()
    value=re.sub(r'^([+-]?)(?=\.)',r'\g<1>0',value)
    if len(value)>128 or not re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:[.][0-9]+)?',value):
        raise ValueError('Invalid or missing amount')
    value=value.replace(',','')
    if '.' in value:value=value.rstrip('0').rstrip('.')
    d=Decimal(value)
    if len(d.as_tuple().digits)>20 or d.as_tuple().exponent < -16:
        raise ValueError('Enter at most 20 digits and 16 decimal places; no amount was rounded')
    return d


def fields(q, required=False):
    result={}
    for k, parse in zip(KEYS,(e.normalize_sub,e.period_key,lambda v:format(opening_amount(v),'f'))):
        v=q.get(k,'').strip()
        if not v and required: raise ValueError(f'Complete {LABELS[KEYS.index(k)]} in the Setup sheet.')
        result[k]=parse(v) if v else ''
    return result


def save(path,q,rows=()):
    values=fields(q)
    w=Workbook();s=w.active;s.title='Setup';d=w.create_sheet('Opening Items')
    def banner(ws, row, last):
        for cell in ws[row][:last]:
            cell.fill=PatternFill('solid',fgColor='193B55');cell.font=Font(color='FFFFFF',bold=True)
        ws.row_dimensions[row].height=24
    s.merge_cells('A1:C1');s['A1']='PROJECT 17029  |  OPENING POOL';banner(s,1,3)
    s.append([]);s.append(['Setup field','Value','Instructions']);banner(s,3,3)
    help_text=('One OF subnominal per workbook. Example: M164.', 'YYYY-MM. Use the last closed month, not the first month to generate.', 'Use the signed independent OF ledger closing balance. Do not copy the sum of Opening Items.')
    for n,(k,label,help_) in enumerate(zip(KEYS,LABELS,help_text),4):
        s.append([label,values[k] or None,help_]);s[f'B{n}'].number_format='@';s[f'B{n}'].fill=PatternFill('solid',fgColor='E4F4EF');s[f'C{n}'].alignment=Alignment(wrap_text=True,vertical='center');s.row_dimensions[n].height=34
    for col,width in zip('ABC',(34,23,66)):s.column_dimensions[col].width=width
    for n,t in enumerate(('Add one row per exception still open at the cutover. Do not include cleared items.','Signed Accounted Value must total the independent OF closing exactly.','For unsplit Receivables, leave Document Number blank and set Branch to Receivables.','Use one of the existing branch labels, e.g. SLP, CCD, Spreadsheet, Manual invoice or Receivables.','Leave Opening Items empty only if there are no open items and the closing is zero.','Upload the workbook, review its values and confirm Register opening pool.'),8):
        s.merge_cells(start_row=n,start_column=1,end_row=n,end_column=3);s.cell(n,1,t);s.row_dimensions[n].height=20
    if q.get('revision'):
        s['A15']='Opening revision (do not edit)';s['B15']=q['revision'];s['A16']='Amend: retain Line IDs; blank ID adds a line. Omitted editable lines are retired.'
    d.append(HEADERS+EXTRA);banner(d,1,len(HEADERS+EXTRA));d.freeze_panes='A2'
    for j,width in enumerate((22,24,22,14,22,28,24,19,18,32,32,36,18),1):
        col=d.column_dimensions[get_column_letter(j)];col.width=width
        col.number_format='@' if j not in (5,6) else '#,##0.00########;[Red](#,##0.00########);0.00'
    for row in rows:
        d.append(tuple(row))
        for cell in d[d.max_row]:
            if cell.value is not None:cell.data_type="s"
    tmp=None
    try:
        with NamedTemporaryFile(dir=path.parent,suffix='.xlsx',delete=False) as f: tmp=Path(f.name)
        w.save(tmp);os.replace(tmp,path)
    finally:
        w.close()
        if tmp:tmp.unlink(missing_ok=True)
    return path.name


def digest(path):
    if not 0<path.stat().st_size<=e.MAX_BYTES: raise ValueError('Opening file exceeds the local file size limit.')
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def text(value):
    if value is None:return ''
    if isinstance(value,date):return value.date().isoformat() if hasattr(value,'hour') else value.isoformat()
    return str(value).strip()


@contextmanager
def read(path):
    try:w=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    except (BadZipFile,KeyError,OSError) as err:raise ValueError('Choose a readable opening pool .xlsx workbook.') from err
    try:
        if not {'Setup','Opening Items'}<=set(w.sheetnames):raise ValueError('Keep the Setup and Opening Items sheets from the downloaded template.')
        setup=w['Setup'];q={}
        for n,(k,label) in enumerate(zip(KEYS,LABELS),4):
            cell=setup[f'B{n}'];value=cell.value
            if setup[f'A{n}'].value!=label or cell.data_type in ('f','e'):raise ValueError('Keep the Setup labels and enter plain values, not formulas.')
            q[k]=value.strftime('%Y-%m') if k=='period' and isinstance(value,date) else text(value)
        q=fields(q,required=True)
        data=w['Opening Items'];data.reset_dimensions();it=data.iter_rows();h=next(it,())
        names=tuple(c.value for c in h)
        while names and names[-1] is None:names=names[:-1]
        width=len(names)
        if names[:8]!=HEADERS or names[8:]!=EXTRA[:width-8]:raise ValueError('Keep the Opening Items headers from the template.')
        if setup['B15'].value is not None:q['revision']=text(setup['B15'].value)
        def rows():
            for n,cells in enumerate(it,2):
                if not any(c.value is not None for c in cells):continue
                if any(c.data_type in ('f','e') for c in cells) or any(c.value is not None for c in cells[width:]):raise ValueError(f'Opening Items row {n}: use plain values in the template columns.')
                vals=[text(c.value) for c in cells[:width]]
                yield n,tuple(vals+['']*(13-len(vals)))
        yield q, rows()
    finally:w.close()
