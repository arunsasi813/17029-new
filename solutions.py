"""What can be done about the issues of a generated draft.

Generation blocks a scope that has an issue. For each kind of issue this module says what it means,
what clears it at the source, and which solution brings the data in now. A solution is one of
generation.TREATMENTS: the user ticks it and generates again, and the run keeps a note of each use.
None of them changes an amount: whatever is missing is taken from what OF booked, so the draft ties
to OF. Anything else is done in Excel: the draft with its open differences is exported to the
template of manual_month.py, corrected and loaded back.
"""
import re
from decimal import Decimal

import rates

REVIEW_LIMIT = Decimal('10.00')  # as generation.REVIEW_LIMIT (test_solutions.py)

FIXES = {
    'placeholder': ('Show the lines without a document as 123456789', 'The lines go to the Exception Pool with their own amounts. The document can be written in the notes later.'),
    'ccd': ('Take the invoices as OF booked them', 'Each invoice becomes one line with the OF amounts and waits in Pending AR. Break it up into tickets when the CCD file is loaded, or with a Receivables file.'),
    'part': ('Take the CCD lines that are there; only the difference waits', 'The CCD lines found for an invoice are used. What OF has more or less becomes one line in Receivables Pending, so what is left is the difference the Input File Review shows. An invoice without any CCD line is taken as OF booked it.'),
    'of-lines': ('Take the difference by SLP reference from OF', 'References that agree keep their SLP lines. Each other reference gets one line for the amount OF has more or less, with the OF DOC, so the month ties.'),
    'repeats': ('Leave the repeated SLP lines out', 'The lines are already left out of this draft. Choose this when the two SLP files overlap.'),
    'interim': ('Use the interim CCD as well', 'A month without its official CCD file is looked up in the interim file loaded for it. The run notes how many invoices it was used for.'),
    'zero': ('Take the month as no movement', 'The OF file is loaded and has no posting for this subnominal, so the month is released without lines.'),
}
TITLES = {
    'MISSING_DOCUMENT': 'Lines without a document',
    'CCD_ALLOCATION': 'Invoices not matched with CCD',
    'OF_CCD_RATE': 'No usable exchange rate',
    'SLP_OVERLAP': 'Lines repeated in two SLP files',
    'EXCHANGE_TAG': 'Exchange IT lines without S or R',
    'INPUT': 'A source file is missing or cannot be used',
    'SCOPE_INPUT': 'The month cannot be generated',
    'OF_TIE_OUT': 'The draft does not agree with OF',
}
NOTED = {  # notes of a run, which do not block it
    'SLP_DOCUMENT_PLACEHOLDER': 'Line without a document, shown as 123456789', 'EXCHANGE_RATE': 'Exchange rate of an invoice', 'TAKEN_FROM_OF': 'Taken from OF', 'SLP_REPEAT_LEFT_OUT': 'Repeated SLP line, left out',
    'NO_MOVEMENT': 'Month without a posting', 'MANUAL_UPLOAD': 'Uploaded from Excel', 'INTERIM_CCD': 'Interim CCD was used', 'CCD_ROUNDING': 'Difference from rounding, settled',
}
DO = {
    'MISSING_DOCUMENT': 'Replace the SLP file by one with the document, or show the lines as 123456789.',
    'CCD_ALLOCATION': 'See the sheet Invoices not matched: what OF and CCD have, and what is missing. Load the CCD file, take the CCD lines that are there, or take the invoice as OF booked it.',
    'OF_CCD_RATE': 'Load the exchange rate file with this currency and month.', 'SLP_OVERLAP': 'Remove the wrong SLP file, or leave the repeated lines out.',
    'EXCHANGE_TAG': 'Correct PROTYP in the Exchange IT file (S or R) and replace it.', 'INPUT': 'Load the file, then generate again.', 'SCOPE_INPUT': 'Load the OF file of the month, then generate again.',
    'OF_TIE_OUT': 'Solve the other issues first; the sheet Differences shows what makes up the amount.',
}
EXAMPLES = 3


def _load(role, month=''):
    return dict(page='inputs', role=role, month=month, label=f'Load {role}' + (f' {month}' if month else ''))


def _around(period):
    """A month, the next one and the one before: where the CCD of an invoice usually is."""
    n = int(period[:4]) * 12 + int(period[5:]) - 1
    return [f'{i // 12:04d}-{i % 12 + 1:02d}' for i in (n, n + 1, n - 1)]


class Tally:
    """Collects the issues of a batch while they are written, then says what can be done about them."""

    def __init__(self):
        self.found, self.months = {}, {}
        self.exchange = {}  # (sub, period) -> the way the invoices were converted, {way: (AED, invoices without a rate)} (rates.Differences)
        self.away = {}  # (sub, period) -> the CCD months in the archive, in words
        self.some, self.gaps = {}, {}  # (sub, period) -> whether CCD has lines of an invoice that does not agree; [OF AED, CCD AED] of these invoices
        self.interim, self.partly, self.loaded = {}, {}, {}  # (sub, period) -> CCD months: interim file only, some lines of an invoice, loaded

    def issue(self, row):
        sub, period, code, ref, text = row
        one = self.found.setdefault((sub, period, code), dict(count=0, refs=[], texts=[], aed=None))
        one['count'] += 1
        if len(one['refs']) < EXAMPLES and str(ref) not in one['refs']:
            one['refs'].append(str(ref))
        if len(one['texts']) < 20 and text not in one['texts']:
            one['texts'].append(str(text))

    def invoice(self, row):
        """A row of generation.INVOICES."""
        both = self.gaps.setdefault((row[0], row[1]), [0, 0])
        both[0] += row[8]
        both[1] += row[9]
        if row[12]:
            self.some[row[0], row[1]] = True

    def unmatched(self, row):
        """The OF AED behind the invoices CCD could not explain, and the CCD months that are not loaded."""
        one = self.found.get((row[0], row[1], 'CCD_ALLOCATION')) or self.found.get((row[0], row[1], 'OF_CCD_RATE'))
        if one is not None:
            one['aed'] = (one['aed'] or 0) + row[9]
        if found := re.search('In the archive, not searched: ([^;]*)', row[14] or ''):
            self.away[row[0], row[1]] = found[1]
        for month, said in re.findall(r'(20\d\d-\d\d): ([^;]*)', row[14] or ''):
            if said == 'in the archive':
                continue
            to = [self.months] if said.startswith('not uploaded') else [self.loaded, *([self.partly] if 'rows, signed' in said else [])]
            for one in to + ([self.interim] if said.endswith('interim file loaded') else []):
                one.setdefault((row[0], row[1]), set()).add(month)

    def advice(self, summary, chosen=()):
        out = []
        for line in summary:
            sub, period, status = line[:3]
            delta = Decimal(line[7]) if line[7] not in (None, '') else None
            for (s, p, code), one in self.found.items():
                if (s, p) == (sub, period) and code in TITLES:
                    entry = dict(sub=sub, period=period, code=code, title=TITLES[code], count=one['count'], refs=one['refs'],
                                 text=one['texts'][0], aed=None if one['aed'] is None else str(one['aed']), steps=[], fixes=[], go=[])
                    self._solve(entry, one, delta, status)
                    entry['fixes'] = [f for f in entry['fixes'] if f not in chosen]
                    out.append(entry)
        return out

    def _solve(self, entry, one, delta, status):
        sub, period, code = entry['sub'], entry['period'], entry['code']
        texts = ' '.join(one['texts'])
        if code == 'MISSING_DOCUMENT':
            entry.update(steps=['Ask for the SLP file with the document number in Other Reference and replace the file, if it can be had.'], fixes=['placeholder'], go=[_load('SLP', period)])
        elif code == 'CCD_ALLOCATION':
            months = sorted(self.months.get((sub, period), ()))
            if months:
                entry['steps'].append('Load the CCD file of ' + ', '.join(months) + ': the invoices may be in it.')
                entry['go'] = [_load('CCD', m) for m in months[:3]]
            if (sub, period) in self.away:
                entry['steps'].append(f'The CCD of {self.away[sub, period]} is in the archive and was not searched. An administrator can bring it back under Admin panel > Archive.')
            # A newer file of a loaded month: those that hold part of an invoice first, then the months around the period.
            part, loaded = self.partly.get((sub, period), set()), self.loaded.get((sub, period), set())
            older = sorted(part, key=lambda m: (m not in _around(period), m)) + [m for m in _around(period) if m in loaded and m not in part]
            if older:
                entry['steps'].append(('The CCD of ' + ', '.join(sorted(part)) + ' holds only part of some invoices. ' if part else '') + 'When a newer CCD file of a loaded month exists, load it as a CCD difference: only its new and changed lines are added.')
                entry['go'] += [dict(page='ccd-diff', role='CCD', month=m, label=f'Load a CCD difference {m}') for m in older[:3]]
            if 'Ambiguous OF subnominal' in texts:
                entry['steps'].append('Some invoices are booked under more than one subnominal in OF. Correct the posting, or take them as booked.')
            if 'Multiple official files' in texts:
                entry['steps'].append('A month has two official CCD files with the invoice. Remove the wrong one in the Input Centre.')
            entry['fixes'] = (['interim'] if self.interim.get((sub, period)) else []) + (['part'] if self.some.get((sub, period)) else []) + ['ccd']
            if (gap := self.gaps.get((sub, period))) and self.some.get((sub, period)):
                entry['steps'].insert(0, f'OF has AED {gap[0]:,.2f} for these invoices and the CCD files AED {gap[1]:,.2f}: AED {gap[0] - gap[1]:,.2f} is the real difference, as in the Input File Review. An invoice that does not agree is left out as a whole.')
        elif code == 'OF_CCD_RATE':
            entry.update(steps=['Load the exchange rate file with this currency and month.'], fixes=['ccd'], go=[dict(page='rates', role='', month=period, label='Load exchange rates')])
        elif code == 'SLP_OVERLAP':
            entry.update(steps=['Check that the two SLP files cover the same lines. Remove the wrong file in the Input Centre if they do not belong together.'], fixes=['repeats'], go=[_load('SLP', period)])
        elif code == 'EXCHANGE_TAG':
            entry.update(steps=['Correct PROTYP in the Exchange IT file (S for a sale, R for a refund) and replace the file.'], fixes=['of-lines'], go=[_load('Exchange IT', period)])
        elif code == 'INPUT':
            for role in one['refs']:
                entry['go'].append(_load(role, period))
            entry.update(steps=[f'Load {" and ".join(one["refs"])} for {period}, then generate again.'] if 'Upload official' in texts else [t for t in one['texts'][:2]], fixes=['of-lines'])
        elif code == 'SCOPE_INPUT':
            if 'No OF postings' in texts:
                entry.update(steps=['Check that the OF file of the month is the full one. If it is, the subnominal had no movement.'], fixes=['zero'], go=[_load('OF', period)])
            else:
                entry.update(steps=[one['texts'][0]] if 'Upload official' not in texts else [f'Load the OF file of {period}, or upload the exceptions of the month from Excel.'], go=[_load('OF', period)])
        elif code == 'OF_TIE_OUT':
            others = [c for (s, p, c) in self.found if (s, p) == (sub, period) and c in TITLES and c != code]
            entry['aed'] = str(delta) if delta is not None else None
            if status == 'VARIANCE REVIEW':
                entry['steps'].append(f'The difference is within AED {REVIEW_LIMIT}. Release the month below as Exchange Impact, or without a line.')
            elif others:
                entry['steps'].append('Solve the other issues first: the difference usually goes with them.')
            else:
                entry['steps'].append('When it is a true exchange difference, the month can be released with an Exchange Impact line, up to the limit an administrator sets under Admin panel > Limits.')
            way, ways = self.exchange.get((sub, period), ('', {}))
            if ways and ways[way][0]:
                least = min((w for w in ways if not ways[w][1]), key=lambda w: abs(ways[w][0]), default=way)
                entry['steps'].append(f'AED {ways[way][0]:,.2f} of it comes from exchange rates. ' + (f'With "{rates.WAYS[least]}" it would be AED {ways[least][0]:,.2f}: see Exchange difference.' if abs(ways[least][0]) < abs(ways[way][0]) else
                                      'Exchange difference lists the invoices.'))
            entry['steps'].append('The Differences table below shows which references make up the amount.')
            if 'CCD_ALLOCATION' in others or 'OF_CCD_RATE' in others:
                entry['fixes'].append('ccd')
            entry['fixes'].append('of-lines')


def meaning(code):
    """(what an issue is, what can be done, whether it blocks the month), for the workbook."""
    return (TITLES[code], DO[code], 'Yes') if code in TITLES else (NOTED.get(code, 'Note'), '', 'No')


def wording(fixes):
    return {f: dict(label=FIXES[f][0], effect=FIXES[f][1]) for f in fixes}
