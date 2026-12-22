import csv, os
from pathlib import Path
from decimal import localcontext
from tempfile import NamedTemporaryFile
import engine

ROLES=('SLP3209','CCD4009-master','Exch docs-IT','Manual invoice','Spreadsheet')
D,F,A,S,T='Document Number','Charged amount-final','Amount in Default Currency','Sale/Refund','Type'
J,I,O='JV Source','Invoice Number','OF DOC'
COLUMNS=(D,F,A,S,T,I+' ',O)
REQUIRED=((D,F,A,S,J),(D,F,A,S),(D,A,S,J),(F,A,S,T,I,O),(D,F,A,S,T,O))


def prepared(path, required):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f,strict=True)
        cols=[x.strip() for x in reader.fieldnames or ()]
        if len(set(cols))!=len(cols) or not set(required)<=set(cols):
            raise ValueError(f'{Path(path).name}: expected columns: {", ".join(required)}')
        reader.fieldnames=cols
        for r in reader:
            if None in r or None in r.values():
                raise ValueError(f'{Path(path).name}: column count mismatch at line {reader.line_num}')
            yield reader.line_num,r


def run(inputs, of, period, subnominal, profile, target):
    month=engine.period_key(period)
    sub=engine.normalize_sub(subnominal)
    if profile!='legacy-five-prepared': raise ValueError('Select an applicable prepared-query profile.')
    if set(inputs)!=set(ROLES): raise ValueError('Select the five prepared exports.')
    paths=[Path(x).resolve() for x in [of,*(inputs[x] for x in ROLES)]]
    target=Path(target).resolve()
    if target in paths or len(set(paths))!=len(paths): raise ValueError('Use distinct files and a separate export destination.')
    of_count=excluded=empty_doc=empty_aed=0
    preview, summary=[],[]
    temp=None
    with localcontext() as ctx:
        ctx.prec=50
        total=of_total=engine.ZERO
        for n,r in engine.rows(of,'OF'):
            if r['Nominal']=='17029' and r['Sub Nominal'].upper()==sub and engine.period_key(r['Financial Period'])==month:
                of_count+=1; of_total+=engine.money(r['Accounted Value'])
        if not of_count: raise ValueError(f'No OF postings for nominal 17029, {sub} and {month}.')
        try:
            with NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',dir=target.parent,suffix='.partial',delete=False) as f:
                temp=Path(f.name); w=csv.writer(f); w.writerow(COLUMNS)
                for i,role in enumerate(ROLES):
                    amount=engine.ZERO; count=0
                    for n,r in prepared(inputs[role],REQUIRED[i]):
                        if i<3:
                            j=r.get(J,'')
                            if j in ('PGE Exchange Rate JV','PGE Invoice'):
                                excluded+=1; continue
                            r[T]='CCD' if not j else ('Exch docs-IT' if j=='exch-IT' else 'SLP')
                        try:
                            fc=format(engine.money(r[F]),'f') if r.get(F,'').strip() else ''
                            aed=engine.money(r[A]) if r[A].strip() else None
                        except ValueError as e:
                            raise ValueError(f'{role} line {n}: {e}') from e
                        doc=r[D] if i!=3 else ''
                        line=[doc,fc,format(aed,'f') if aed is not None else '',r[S],r[T],r[I] if i==3 else '',r[O] if i>=3 else '']
                        w.writerow(line)
                        if len(preview)<25: preview.append(line)
                        count+=1; empty_doc+=not bool(doc.strip()); empty_aed+=aed is None
                        if aed is not None: amount+=aed
                    total+=amount; summary.append([role,count,format(amount,'f')])
            os.replace(temp,target)
        finally:
            if temp: temp.unlink(missing_ok=True)
        return dict(month=month, subnominal=sub, profile=profile, of_count=of_count, of_aed=format(of_total,'f'), append_aed=format(total,'f'), delta=format(total-of_total,'f'), excluded=excluded, empty_doc=empty_doc, empty_aed=empty_aed, summary=summary, columns=COLUMNS, preview=preview, name=target.name)
