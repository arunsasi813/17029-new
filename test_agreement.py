"""Random steps of a month's work: after each one every subnominal still agrees with OF, and every entry with its lines.

The steps call what the screens call. One that is refused must change nothing, so it counts as well.
A failure names the seed and the steps that led to it.
"""
import random
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal as D

import accounts
import entries
import of_gap
import offsets
import operations
import pool
import reopen
import split
import tagging
from testkit import Home

SUBS = ('M692', 'M164')
DOCS = tuple(f'28582123{n:02d}' for n in range(10))
ACCOUNTS = {'RAF': ('21150', 'R01'), 'LG': ('21160', ''), 'EXCHANGE': ('59000', 'Z<CUR>')}
WHY = 'random step'
SEEDS, STEPS = (5, 6), 110


class Agreement(Home):
    def setUp(self):
        super().setUp()
        self.scope(*SUBS)
        for key, (nominal, sub) in ACCOUNTS.items():
            accounts.save_account(self.home, dict(key=key, name=key, nominal=nominal, sub=sub, text='<ENTRY> <DOC>', single=str(int(key == 'EXCHANGE'))), 'boss')
        operations.save_maximum(self.home, '2.00', WHY, 'boss')

    # ---- helpers
    def one(self, query, *args):
        rows = self.sql(query, *args)
        if not rows:
            raise ValueError('there is nothing to do this with')
        return self.r.choice(rows)

    def arrives(self, sub, doc, aed, ofdoc='', **more):
        """A line from OF: the pool gets it and the closing balance moves with it."""
        self.item(doc, str(aed), sub, ofdoc=ofdoc, **more)
        self.save('UPDATE scope SET balance=? WHERE sub=?', str(D(self.sql('SELECT balance FROM scope WHERE sub=?', sub)[0][0]) + aed), sub)

    def money(self):
        return D(self.r.randint(-40000, 40000)) / 100 or D(1)

    def free_line(self):
        return self.one("SELECT i.line_uid,i.aed FROM item i LEFT JOIN item_account a USING(line_uid) WHERE i.sub='M692' AND i.state='open' AND coalesce(a.entry,'')='' ORDER BY i.id")

    def waiting(self):
        return self.one("SELECT id FROM entry WHERE state='waiting' ORDER BY rowid")[0]

    # ---- the steps
    def do_arrive(self):
        self.arrives(self.r.choice(SUBS), self.r.choice(DOCS + ('',)), self.money(), ccy=self.r.choice(('AED', 'USD', '')), tag=self.r.choice(('Sale', 'Refund')))

    def do_arrive_without_documents(self):
        self.arrives(self.r.choice(SUBS), '', self.money(), ccy='AED', tag='', branch='Receivables', state='pending', inv=str(self.r.randint(7000, 7999)))

    def do_arrive_pair(self):
        sub, doc, aed = self.r.choice(SUBS), self.r.choice(DOCS), self.money()
        self.arrives(sub, doc, aed)
        self.arrives(sub, doc, -aed + self.r.choice((0, D('0.01'), D('0.40'))))

    def do_accounts(self):
        uid, aed = self.free_line()
        pick = lambda: self.r.choice((*ACCOUNTS, 'TRANSFER'))
        give = lambda key: dict(account=key, to='M164' if key == 'TRANSFER' else '')
        shares = [dict(give(pick()), aed=str(round(D(aed) * self.r.randint(5, 60) / 100, 2))) for _ in range(self.r.randint(0, 3))]
        tagging.give(self.home, [uid], dict(give(pick() if not shares or self.r.random() < 0.3 else None), amounts=shares), 'me')

    do_accounts_again = do_accounts

    def do_entry(self):
        q = dict(sub='M692', comment=self.r.choice(('', 'Reviewed and cleared in <MONTH>')))
        done = entries.generate(self.home, q, entries.preview(self.home, q)['proof'], 'me')
        self.accounting(done['id'])

    def do_posting(self):
        """The entry comes back from OF next month, now and then with a document missing."""
        ident = self.waiting()
        ref = str(262500000 + self.sql('SELECT rowid FROM entry WHERE id=?', ident)[0][0])
        entries.set_ref(self.home, ref, 'me', ident=ident)
        if not self.sql('SELECT 1 FROM item WHERE ofdoc=?', ref):
            for r in self.stored(ident)['rows']:
                if r[9] and D(r[5]) and self.r.random() < 0.9:
                    self.arrives('M692', r[0], D(r[5]), ref, branch='Spreadsheet', tag='Spreadsheet')
        self.save('UPDATE scope SET last=?', pool.next_month(self.sql('SELECT last FROM scope')[0][0]))
        entries.clear(self.home, ident, '0', 'me')

    def do_cancel(self):
        entries.cancel(self.home, self.waiting(), WHY, 'me')

    def do_offset(self):
        offsets.generate(self.home, self.r.choice(SUBS), self.r.choice(('0', '0.50')), self.r.choice(('exchange', 'no-line')))

    def do_manual_offset(self):
        sub = self.r.choice(SUBS)
        rows = self.sql("SELECT line_uid,aed FROM item WHERE sub=? AND state IN ('open','pending') ORDER BY id", sub)  # every line Manual Reco lists
        near = [[a, b] for a, x in rows for b, y in rows if D(x) > 0 > D(y) and abs(D(x) + D(y)) <= 2]
        if not near:
            raise ValueError('no two lines are near enough')
        both = self.r.choice(near)
        operations.check(self.home, sub, both, None, operations.check(self.home, sub, both, tol='2')['proof'], WHY, '2')

    def do_reopen(self):
        code = self.one('SELECT DISTINCT code FROM offset_batch_member WHERE child NOT IN (SELECT child FROM group_reversal) ORDER BY code')[0]
        reopen.reopen(self.home, code, 'me', None, reopen.reopen(self.home, code, 'me')['proof'], WHY)

    def do_split(self):
        uid, aed = self.free_line()
        part = round(D(aed) / 3, 2)
        split.split(self.home, uid, [dict(aed=str(part)), dict(aed=str(D(aed) - part), doc=self.r.choice(DOCS))], WHY, 'me')

    do_split_again = do_split

    def do_undo_split(self):
        split.undo(self.home, self.one("SELECT line_uid FROM item WHERE parent IS NOT NULL AND state='open' ORDER BY id")[0], WHY, 'me')

    do_undo_split_again = do_undo_split

    def do_close_difference(self):
        sub = self.r.choice(SUBS)
        found = of_gap.read(self.home, sub)
        of_gap.post(self.home, sub, found['keys'], WHY, 'me', None, True, found['proof'])

    def do_take_back(self):
        of_gap.take_back(self.home, self.one("SELECT id FROM gap_post WHERE back_at='' ORDER BY id")[0], WHY, 'me')

    # ---- what must hold
    def stored(self, ident):
        with closing(offsets.connect(self.home)) as c:
            return entries.unpack(c.execute('SELECT payload FROM entry WHERE id=?', (ident,)).fetchone()[0])

    def accounting(self, ident):
        """The entry worked out again from its lines: a document per account, exchange in one line per currency."""
        kept, docs, exchange, want = self.stored(ident), defaultdict(list), defaultdict(D), Counter()
        for r in kept['lines']:
            docs[r[1]].append(dict(ccy=r[5] or 'AED', aed=D(r[6]), account=r[7], to=r[8]))
        for doc, lines in docs.items():
            want[doc, '17029', 'M692', -sum(x['aed'] for x in lines)] += 1
            for key, to in {(x['account'], x['to']) for x in lines}:
                mine = [x for x in lines if (x['account'], x['to']) == (key, to)]
                total, ccy = sum(x['aed'] for x in mine), {x['ccy'] for x in mine}
                if key == 'EXCHANGE':
                    exchange['Z' + (ccy.pop() if len(ccy) == 1 else 'AED')] += total
                else:
                    want[(doc, '17029', to, total) if key == 'TRANSFER' else (doc, *ACCOUNTS[key], total)] += 1
        for sub, total in exchange.items():
            want['', '59000', sub, total] += 1
        got = Counter((r[0] if r[1] != '59000' else '', r[1], r[2], D(r[5])) for r in kept['rows'])
        self.assertEqual(got, Counter({k: n for k, n in want.items() if k[3]}))
        self.assertEqual(sum(D(r[5]) for r in kept['rows']), 0)

    def agrees(self):
        with closing(offsets.connect(self.home)) as c:
            self.assertEqual({s: x['unexplained'] for s, x in of_gap.figures(c).items()}, dict.fromkeys(SUBS, 0))
        self.assertEqual(self.sql("SELECT p.line_uid FROM item k JOIN item p ON p.id=k.parent WHERE p.state<>'superseded'"), [], 'a line and its parts are both there')
        self.assertEqual(self.sql("SELECT a.line_uid FROM item_account a LEFT JOIN item i USING(line_uid) WHERE coalesce(i.state,'') NOT IN ('open','pending','offset')"), [], 'an account of no line')
        self.assertEqual(self.sql("SELECT id FROM entry n WHERE state='waiting' AND lines<>(SELECT count(*) FROM item_account WHERE entry=n.id)"), [], 'an entry lost a line')

    def test_every_step_keeps_the_pool_in_agreement_with_of(self):
        steps, done = sorted(n for n in dir(self) if n.startswith('do_')), Counter()
        for seed in SEEDS:
            self.r, trail = random.Random(seed), []
            for _ in range(STEPS):
                name = self.r.choice(steps)
                try:
                    getattr(self, name)()
                    trail.append(name)
                    done[name] += 1
                except ValueError as exc:
                    trail.append(f'({name}: {str(exc)[:40]})')
                try:
                    self.agrees()
                except AssertionError as exc:
                    self.fail(f'Seed {seed}, after {", ".join(trail[-8:])}: {exc}')
        self.assertEqual(set(steps) - set(done), set(), 'steps that never worked')
