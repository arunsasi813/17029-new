"""Native desktop workbook contract for opening balances."""
from contextlib import contextmanager
from datetime import date
from zipfile import BadZipFile
import hashlib

import accounts
import engine as e
import report_style

HEADERS=('Document Number','Invoice Number','OF DOC','Currency','Entered Value','Accounted Value (AED)','Branch','OF GL Date')
EXTRA=('Sale / Refund','Comment','Final remarks','Notes','Line ID')
LABELS=('Subnominal','Cutover month','Independent OF closing (AED)')
KEYS=('sub','period','closing')


def opening_amount(value):
    # Opening files can contain historical values with many decimals. Like every uploaded
    # amount, they are rounded to 2 decimals, half up (engine.round2).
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
        raise ValueError('Enter at most 20 digits and 16 decimal places.')
    return e.round2(d)


def fields(q, required=False):
    result={}
    for k, parse in zip(KEYS,(e.normalize_sub,e.period_key,lambda v:format(e.typed_money(v,'closing balance'),'f'))):
        v=q.get(k,'').strip()
        if not v and required: raise ValueError(f'Complete {LABELS[KEYS.index(k)]} in the Setup sheet.')
        result[k]=parse(v) if v else ''
    return result


def save(path,q,rows=()):
    """The Setup and Opening Items sheets, empty for a new opening or filled from a registered one."""
    values=fields(q)
    with report_style.Book(path,'Opening Pool',cover=False) as b:
        s,look=b.book.add_worksheet('Setup'),b.look
        colour=dict(font_color='#'+look['title_ink'],bg_color='#'+look['title']) if b.coloured else {}
        head=dict(font_color='#'+look['ink'],bg_color='#'+look['head']) if b.coloured else {}
        entry=b.format(num_format='@',border=1,border_color='#B8C2D0',valign='vcenter',bold=True,**({'bg_color':'#'+look['band']} if b.coloured else {}))
        plain,wrap=b.format(valign='vcenter'),b.format(valign='vcenter',text_wrap=True)
        for col,width in enumerate((34,23,66)):s.set_column(col,col,width)
        s.set_landscape();s.fit_to_pages(1,0)
        s.set_row(0,34);s.merge_range(0,0,0,2,'PROJECT 17029  |  OPENING POOL',b.format(bold=True,font_size=15,valign='vcenter',indent=1,**colour))
        s.set_row(2,24)
        for col,t in enumerate(('Setup field','Value','Instructions')):s.write_string(2,col,t,b.format(bold=True,valign='vcenter',**head))
        help_text=('One OF subnominal per workbook. Example: M164.', 'YYYY-MM. Use the last closed month, not the first month to generate.', 'Use the signed independent OF ledger closing balance. Do not copy the sum of Opening Items.')
        for n,(k,label,help_) in enumerate(zip(KEYS,LABELS,help_text),3):
            s.set_row(n,34);s.write_string(n,0,label,plain)
            if values[k]:s.write_string(n,1,values[k],entry)
            else:s.write_blank(n,1,None,entry)
            s.write_string(n,2,help_,wrap)
        for n,t in enumerate(('Add one row per exception still open at the cutover. Do not include cleared items.','Signed Accounted Value must total the independent OF closing exactly.','For unsplit Receivables, leave Document Number blank and set Branch to Receivables.','Use one of the existing branch labels, e.g. SLP, CCD, Spreadsheet, Manual invoice or Receivables.','Leave Opening Items empty only if there are no open items and the closing is zero.','Upload the workbook, review its values and confirm Register opening pool.'),7):
            s.set_row(n,20);s.merge_range(n,0,n,2,t,plain)
        if q.get('revision'):
            s.write_string(14,0,'Opening revision (do not edit)',plain);s.write_string(14,1,q['revision'],b.format(num_format='@'));s.write_string(15,0,'Amend: retain Line IDs; blank ID adds a line. Omitted editable lines are retired.')
        b.sheet('Opening Items',HEADERS+EXTRA,rows,(4,5),widths=dict(enumerate((22,24,22,14,22,28,24,19,18,32,32,36,18))),freeze=0,text=(0,1,2,3,6,7,8,9,10,11,12))
        s.activate()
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
    from openpyxl import load_workbook  # slow to load, and most sessions never read a workbook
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
        if names[:8]!=HEADERS or accounts.headings(names[8:])!=EXTRA[:width-8]:raise ValueError('Keep the Opening Items headers from the template.')
        if setup['B15'].value is not None:q['revision']=text(setup['B15'].value)
        def rows():
            for n,cells in enumerate(it,2):
                if not any(c.value is not None for c in cells):continue
                if any(c.data_type in ('f','e') for c in cells) or any(c.value is not None for c in cells[width:]):raise ValueError(f'Opening Items row {n}: use plain values in the template columns.')
                vals=[text(c.value) for c in cells[:width]]
                yield n,tuple(vals+['']*(13-len(vals)))
        yield q, rows()
    finally:w.close()
