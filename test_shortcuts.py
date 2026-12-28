"""Quicker ways to an answer: a number compared before the text, one pass for many documents, rows of a sheet put together by the
database. Each must give what the plain way gives, here on texts and numbers made at random."""
import json
import random
import re
import sqlite3
import zipfile
import zlib
from contextlib import closing
from unittest import mock

import accounts
import linefiles
import lookup
import offsets
import pool
import report_builder
import report_style as rs
import reports
import tagging
import ticket360
import tickets
import wildcard
from testkit import MONTH, Home, put_lines

T, N, U, V, M, I = linefiles.T, linefiles.N, linefiles.U, linefiles.V, linefiles.M, linefiles.I


def table(*columns):
    return linefiles.Table('inputs', 'file', columns, (columns[1][0],), (columns[0][0],))


class Numbers(Home):
    """Lines as the files store them, in DuckDB."""

    def setUp(self):
        super().setUp()
        self.lines = linefiles.Lines(self.home)
        self.addCleanup(self.lines.close)
        self.db = self.lines.db

    def store(self, name, spec, rows):
        kinds = ', '.join(f'{n} {"INTEGER" if k == I else k if k == M else "VARCHAR"}' for n, k, _ in spec.columns)
        self.db.execute(f'CREATE OR REPLACE TABLE raw({kinds})')
        self.db.executemany(f"INSERT INTO raw VALUES({','.join('?' * len(spec.columns))})", rows)
        self.db.execute(f'CREATE OR REPLACE TABLE {name} AS SELECT {spec.stored()} FROM raw')

    def test_a_pattern_never_loses_a_line_to_the_number_test(self):
        both = table(('line', I), ('doc', T), ('g_doc', V, '{doc}'), ('ofdoc', N), ('inv', V))
        coded = table(('line', I), ('doc', T), ('carrier', V))
        found = let = patterns = 0
        for seed in range(6):
            r = random.Random(seed)
            digits = lambda n: ''.join(r.choice('0123456789' if r.random() < .5 else '28210') for _ in range(n))
            numbers, codes = [digits(10) for _ in range(40)], ['176', '235', digits(3)]
            odd = lambda: r.choice(['', 'ABC', digits(6), digits(12), digits(14), 'EK' + digits(10), digits(5) + '-' + digits(5), ' ' + digits(10), '-' + digits(10), digits(3) + '--' + digits(10), '10002/26-27'])
            doc = lambda: r.choice([r.choice(numbers), r.choice(numbers), r.choice(codes) + r.choice(numbers), r.choice(codes) + '-' + r.choice(numbers), odd()])
            rows = [(i, doc(), r.choice([None, None, doc()]), r.choice([digits(r.randrange(1, 12)), 'X1', '0' + digits(4)]), r.choice(['100022627R', digits(6), 'Inv 12', ''])) for i in range(200)]
            self.store('a', both, rows)
            carriers = [r.choice(['176', '176', '', None, r.choice(codes), '17', '0176', 'EK', '176-', digits(5)]) for _ in rows]
            self.store('b', coded, [(x[0], x[1], c) for x, c in zip(rows, carriers)])
            texts = [x for row, c in zip(rows, carriers) for x in (row[1], (c or '') + row[1], row[3], row[4]) if x]
            for _ in range(60):
                p = r.choice(texts)
                for _ in range(r.randrange(1, 4)):
                    at, n = r.randrange(len(p) + 1), r.choice([0, 1, 1, 2, 3, 5, 8])
                    p = p[:at] + r.choice(['%', '%', '*', '*' * n, '%*']) + p[at + n:]
                p = wildcard.clean(r.choice([p, p, '%' + p, p + '%', p.replace('-', ''), '%' + p + '%']))
                if not wildcard.used(p) or not p.strip('%'):
                    continue
                patterns += 1
                sql, args = ticket360.matching(p)[:2]
                for name, spec, wanted, (exact, given) in (('a', both, [('doc', p)], wildcard.ticket('doc', p)),
                                                          ('a', both, [('doc', p), ('g_doc', p), *wildcard.others(p)], wildcard.either(wildcard.pool(p), wildcard.document('g_doc', p))),
                                                          ('b', coded, [('doc', p)], (sql.replace(' AND l.near AND ', '', 1).replace('l.', ''), args))):
                    n, held, near = self.db.execute(f'SELECT count(*) FILTER (fits), count(*) FILTER (fits AND near IS TRUE), count(*) FILTER (near) FROM (SELECT ({self.lines.dialect(exact, given)}) AS fits, near '
                                                    f'FROM (SELECT {spec.logical()}, {spec.near(wanted)} AS near FROM {name}))', given).fetchone()
                    self.assertEqual(held, n, (seed, p, name, spec.near(wanted)))
                    found, let = found + n, let + near
        self.assertGreater(patterns, 250)
        self.assertGreater(found, 5000)
        self.assertLess(let, 200 * 3 * patterns * .6)  # and it is of use

    def test_the_number_test_of_a_ticket(self):
        near = linefiles.TABLES['emd_row'].near
        self.assertEqual(near([('ticket', '28212345*7')]), '(ticket_n IS NULL OR (ticket_n BETWEEN 2821234500 AND 2821234599 AND ticket_n%10=7))')
        self.assertIn('emd_n%1000=345', near([('emd', '%345')]))
        self.assertEqual(near([('emd', 'AB%')]), '(emd_n IS NULL OR false)')
        self.assertEqual(near([('emd', '%')]), '(emd_n IS NULL OR (true))')

    def test_bulk_lookup_compares_numbers(self):
        letters = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        spec = table(('id', I), ('doc', T), ('uid', U, 'id'), ('whole', N), ('g_doc', V, '{doc}'), ('fc', M), ('aed', M, 'fc'), ('txt', V))
        names = [n for n in spec.names if n != 'id']
        fields, pairs = {n: 'i.' + n for n in names}, 0
        with mock.patch.dict(linefiles.TABLES, test=spec):
            for seed in range(5):
                r = random.Random(seed)
                d = lambda n: ''.join(r.choice('0123456789' if r.random() < .5 else '0012') for _ in range(n))
                known = [d(10) for _ in range(30)]
                ticket = lambda: r.choice([(n := r.choice(known)), n, '176' + n, '000' + n, '176-' + n, None, '', 'ABC', d(4), d(12), d(14), n + 'a', ' ' + n, n[:3] + ' ' + n[3:], n[:4] + '/' + n[4:], '0' + n])
                money = lambda: r.choice([None, '0.00', '-0.01', f'{r.randrange(-99999, 99999) / 100:.2f}', '100.00', '-100.00'])
                rows = [(i, ticket(), r.choice(['L' + ''.join(r.choice(letters) for _ in range(9)), 'L000000' + d(3), 'l00000001a', 'odd']), r.choice([d(r.randrange(1, 19)), str(r.randrange(1000)), '0', '007', 'X1', '', None, '12-3']),
                         r.choice([None, None, None, ticket()]), money(), money(), r.choice(['', 'a', 'A ', 'B 1', None])) for i in range(1, 120)]
                self.store('stored', spec, rows)
                self.db.execute(f"CREATE OR REPLACE VIEW v AS SELECT {spec.logical()}, {', '.join(f'{sql} AS {n}_n' for n, (_, sql) in spec.numbers().items())} FROM stored")
                c = sqlite3.connect(':memory:')
                self.addCleanup(c.close)
                for name, f in (('lk_cents', lookup._cents),):
                    c.create_function(name, 1, f, deterministic=True)
                c.execute(f"CREATE TABLE v(id INTEGER,{','.join(n + ' TEXT' for n in names)})")
                c.executemany(f"INSERT INTO v VALUES({','.join('?' * len(spec.names))})", self.db.execute(f"SELECT {','.join(spec.names)} FROM v").fetchall())
                texts = {n: [str(x[i]) for x in rows if x[i] is not None] for i, n in enumerate(spec.names)}

                def typed(n):
                    v = r.choice(texts[n if r.random() < .8 else r.choice(names)])
                    return lookup._cell(r.choice([v, v, v.replace('-', ''), v[:3] + r.choice('- /') + v[3:], '0' + v, v.lstrip('0'), v[-r.randrange(1, 12):], v.lower(), '٣' + v]))
                for _ in range(40):
                    rules = [[dict(field=(n := r.choice(names)), how=(how := r.choice(['amount', 'amount_abs'] if n in ('fc', 'aed') else ['same', 'ticket', 'last', 'exact'])), input=n, value='',
                                   n=r.choice([1, 2, 6, 9, 10, 11, 13, 14, 18, 19]) if how == 'last' else None) for _ in range(r.choice([1, 1, 2]))] for _ in range(r.choice([1, 1, 2]))]
                    data = dict(headers=names, rows=[[typed(n) for n in names] for _ in range(r.randrange(1, 30))])
                    c.execute('DROP TABLE IF EXISTS given')
                    c.execute(f"CREATE TABLE given({','.join(names)})")
                    c.executemany(f"INSERT INTO given VALUES({','.join('?' * len(names))})", data['rows'])
                    want = set()
                    for rule in rules:
                        key = lambda x, at: lookup._key(x['how'], at + x['field'], x['n'])
                        want |= {i for (i,) in c.execute('SELECT i.id FROM v i JOIN given l ON ' + ' AND '.join(f"{key(x, 'i.')}={key(x, 'l.')} AND {key(x, 'l.')}<>''" for x in rule))}
                    sql, args = lookup._fitting(fields, dict(rules=rules), data, 'test')
                    got = {i for (i,) in self.db.execute(f'SELECT i.id FROM v i WHERE {sql}', args).fetchall()}
                    self.assertLessEqual(want, got, (seed, rules))
                    pairs += len(want)
        self.assertGreater(pairs, 3000)

    def test_lists_reach_duckdb_as_they_are(self):
        r = random.Random(1)
        texts = [''.join(r.choice(['"', "'", ',', '\t', '|', '\\', 'é', '\u00a0', '中', '1', 'a', ' ', '\u2028', '\ufeff', '-']) for _ in range(r.randrange(1, 9))) for _ in range(3000)]
        for values in (texts, texts + ['a\x1fb'], texts + [None], [], ['']):
            sql, arg = linefiles.many(values)
            self.assertEqual([x for (x,) in self.db.execute(f'SELECT {sql}', [arg]).fetchall()], values)
        numbers = [r.randrange(-2 ** 62, 2 ** 62) for _ in range(3000)]
        sql, arg = linefiles.many(numbers, 'BIGINT')
        self.assertEqual([x for (x,) in self.db.execute(f'SELECT {sql}', [arg]).fetchall()], numbers)
        got = self.db.execute(f"SELECT d FROM {self.lines.listed('d', [*texts, 'x' * 5000, '', None, 'one\ntwo', 'three\rfour'])}").fetchall()
        self.assertEqual(sorted(x for (x,) in got), sorted([*texts, 'x' * 5000, 'one', 'two', 'three four']))
        self.assertEqual(self.lines.listed('d', ['', None]), '')


def told(f):
    """What f() gives, or the reason it refuses."""
    try:
        return f()
    except ValueError as exc:
        return str(exc)


class Chains(Home):
    def test_originals_of_many_documents_are_those_of_each(self):
        """Registers with and without airline codes, two codes for one number, long chains and rings."""
        known = rings = 0
        with closing(pool.db(self.home)) as c, c, linefiles.Lines(self.home, pool=c) as lines:
            c.execute('BEGIN IMMEDIATE')
            for seed in range(45):
                r = random.Random(seed)
                n, base = r.choice((3, 12, 60)), r.randrange(10 ** 9, 9 * 10 ** 9)
                ticket = lambda: r.choice(('', '', '176', '176', '001')) + f'{base + r.randrange(n):010d}'
                links, ordered = {}, r.random() < .6  # ordered: a ticket is only issued for one of a lower number, so there is no ring
                for _ in range(int(n * r.choice((.3, 1, 2)))):
                    new, old = ticket(), ticket()
                    if new != old and not (ordered and int(new[-10:]) <= int(old[-10:])):
                        links.setdefault(new, old)
                linefiles.drop(c, 'ticket_link', 1)
                lines.write('ticket_link', 1, list(links.items()))
                docs = [r.choice((d, d, d[:3] + '-' + d[3:] if len(d) == 13 else d, ' ' + d, d + '\u00a0', d[1:], 'x' + d, '', d + ' 1', d[:2] + '-' + d[2:])) for d in (ticket() for _ in range(r.choice((1, 5, 60))))]
                plain = tickets.Known(links)
                for either in (False, True):
                    want = told(lambda: {d: tickets.resolve(plain, d, either) for d in docs})
                    self.assertEqual(told(lambda: (lambda of: {d: of(d) for d in docs})(tickets.Originals(lines, r.choice((docs, ['\n'.join(docs)])), either=either))), want, seed)
                    self.assertEqual(told(lambda: (lambda k: {d: tickets.resolve(k, d, either) for d in docs})(tickets.Known(lines.chains(docs)))), want, seed)
                    known, rings = known + (isinstance(want, dict) and sum(map(bool, want.values()))), rings + isinstance(want, str)
                some = sorted(links)[:20]
                self.assertEqual(told(lambda: (lambda of: {d: of(d) for d in some})(tickets.Originals(lines, some, exact=True))), told(lambda: {d: tickets.root(plain, d) for d in some}), seed)
                want = told(lambda: {d: tickets.resolve(plain, d) for d in docs})
                for count in (1, 10 ** 6):  # looked up, and in one pass; in SQL the same
                    of = told(lambda: tickets.among(lines, count, docs))
                    self.assertEqual(of if isinstance(of, str) else {d: of(d) for d in docs}, want, seed)
                    if isinstance(want, dict):
                        join, column = tickets.with_original('d')
                        self.assertEqual(sorted(lines.db.execute(f"SELECT d,{column} FROM (SELECT unnest(?::VARCHAR[]) AS d) {join}", [docs]).fetchall()), sorted((d, want[d]) for d in docs), seed)
        self.assertGreater(known, 200)
        self.assertGreater(rings, 1)


class Sheets(Home):
    """Rows of a sheet put together by DuckDB or SQLite are those Python writes from the values."""
    HEAD = ('Item ID', 'Document', 'Accounted AED', 'Entered Value', 'Remarks', 'Changed by', 'Source line')
    TEXTS = ['00012', '', None, 'A-1', ' lead', 'trail ', '<b>&', 'x & y', 'a\nb', '_x0041_', 'x\x01y', 'Total', '1E5', 'é漢', '٣', "'q", '"', 'a|b', 'a| b', '|', '\u00a0x', 'x\u2003', '😀', '[1]', 'z' * 40000, '1234', '\x7f', '=1+1', '\\']
    MONEY = ['0.00', '-0.00', '0', '0.01', '-0.01', '-367.25', '10.5', '10', '123456789012.34', '1234567890123.45', '-999999999999.99', '000.50', '-07.25', '1e3', 'n/a', '', None, ' 5.00', '٣.٢٥', '1234567890123456.78', '.50']

    def book(self, name, rows, headers=HEAD, **more):
        with rs.Book(self.home / name, 'T') as b:
            count = b.sheet('S', headers, rows, (2, 3), **more)
        with zipfile.ZipFile(self.home / name) as z:
            self.assertIsNone(z.testzip())
            sheets = [z.read(n).decode() for n in z.namelist() if n.startswith('xl/worksheets/')]
        seen = {}  # styles in the order they appear: when each was made is of no matter
        return count, [re.sub(r' s="(\d+)"', lambda m: f' s="#{seen.setdefault(m[1], len(seen))}"', s) for s in sheets[1:]], re.findall(r'<v>[^<]*</v>', sheets[0])

    def test_both_databases_give_the_rows_python_writes(self):
        r = random.Random(3)
        rows = [(i, r.choice(self.TEXTS), r.choice(self.MONEY), r.choice(self.MONEY), r.choice(self.TEXTS), 'me', r.choice([None, i])) for i in range(1, 900)]
        rows += [(i, f'{i:010d}', f'{i}.25', '-1.00', 'plain', 'me', i) for i in range(900, 2000)]
        lite = sqlite3.connect(':memory:')
        self.addCleanup(lite.close)
        lite.execute('CREATE TABLE t(id INTEGER,doc TEXT,aed TEXT,fc TEXT,remarks TEXT,who TEXT,line INTEGER)')
        lite.executemany('INSERT INTO t VALUES(?,?,?,?,?,?,?)', rows)
        columns = ('id', 'doc', 'aed', 'fc', 'remarks', 'who', 'line')
        with linefiles.Lines(self.home) as lines:
            lines.db.execute('CREATE TABLE t(id INTEGER,doc VARCHAR,aed VARCHAR,fc VARCHAR,remarks VARCHAR,who VARCHAR,line INTEGER)')
            lines.db.executemany('INSERT INTO t VALUES(?,?,?,?,?,?,?)', rows)
            for sample in (1, 300):
                with mock.patch.object(rs, 'SAMPLE', sample):
                    want = self.book('a.xlsx', rows)
                    self.assertEqual(want[0], sum(x[0] != 'Total' for x in rows))
                    for run in (lite, lines):
                        for joins in (True, False):
                            with mock.patch.object(rs, 'JOINS', joins and rs.JOINS):
                                self.assertEqual(self.book('b.xlsx', lambda cells: cells.rows(run, columns, 'FROM t ORDER BY id', whole=[0, 6])), want)
            # A sheet that continues, rows from both sides in one order, a text first, and nothing at all.
            half = lambda cells: rs.merged(cells.rows(lite, columns, 'FROM t WHERE id%3=0 ORDER BY id', whole=[0, 6], keys=['id']), cells.rows(lines, columns, 'FROM t WHERE id%3<>? ORDER BY id', (0,), [0, 6], ['id']))
            self.assertEqual(self.book('c.xlsx', half, capacity=750), self.book('d.xlsx', rows, capacity=750))
            for run in (lite, lines):
                turned = lambda cells: cells.rows(run, ('doc', 'who', 'aed', 'fc'), 'FROM t ORDER BY id')
                self.assertEqual(self.book('e.xlsx', turned, self.HEAD[1:5]), self.book('f.xlsx', [(x[1], x[5], x[2], x[3]) for x in rows], self.HEAD[1:5]))
                self.assertEqual(self.book('g.xlsx', lambda cells: cells.rows(run, columns, 'FROM t WHERE 1=0', whole=[0, 6])), self.book('h.xlsx', []))

    def test_names_of_users(self):
        with mock.patch.dict('people._names', {'s1': "Ana O'Neil"}, clear=True):
            sql = rs.Cells.person('who', ['DOM\\S1', 'other', '', None])
            self.assertEqual(sql, "CASE who WHEN 'DOM\\S1' THEN 'Ana O''Neil (s1)' ELSE who END")
            self.assertEqual(rs.Cells.person('who', ['other']), 'who')

    def test_the_checksum_of_two_parts(self):
        r = random.Random(2)
        for n in (0, 1, 7, 100_003):
            a, b = r.randbytes(50), r.randbytes(n)
            self.assertEqual(rs._joined(zlib.crc32(a), zlib.crc32(b), n), zlib.crc32(a + b))

    def test_a_query_that_fails_leaves_nothing_behind(self):
        def broken(cells):
            yield from ([i, 'x' * 50] for i in range(40000))
            raise RuntimeError('stopped')
        with self.assertRaisesRegex(RuntimeError, 'stopped'):
            self.book('a.xlsx', broken)
        self.assertEqual((list(self.home.iterdir()), rs._Rows.marked), ([], {}))
        with mock.patch.object(rs, 'ZIP64_LIMIT', 100_000), self.assertRaisesRegex(ValueError, 'Export fewer lines'):
            self.book('a.xlsx', ([i, 'x' * 50] for i in range(4000)))
        self.assertEqual((list(self.home.iterdir()), rs._Rows.marked), ([], {}))


class Reports(Home):
    def test_a_join_with_a_long_register_is_the_same_in_parts(self):
        """Tickets as every file writes them, irregular ones among them, open, offset in the database and offset in files."""
        r = random.Random(8)
        self.scope('M164', 'M692')
        doc = lambda: r.choice([f'{r.randrange(60):010d}', f'176{r.randrange(60):010d}', f'176-{r.randrange(60):010d}', f' {r.randrange(60):010d}', 'ABC', ''])
        with closing(pool.db(self.home)) as c, c:
            for i in range(300):
                for v in (5, -5):
                    pool.insert(c, r.choice(('M164', 'M692')), MONTH, 'SLP', doc(), '', '', 'AED', v, v, 'x', i, 'open', tag=r.choice(('Sale', 'Refund')))
        with mock.patch('closed.LEAST', 1), mock.patch('closed.SWEEP', 1):
            offsets.generate(self.home, 'M164', '0', 'exchange')
        self.assertTrue(self.sql("SELECT 1 FROM closed_pack"))
        put_lines(self.home, 'ticket_link', 1, [(t, f'{n + 500:010d}') for n in range(0, 60, 2) for t in {r.choice((f'{n:010d}', f'176{n:010d}'))}])
        for n in (1, 2, 3):
            self.save("INSERT INTO ticket_file(id,period,name,actor,at) VALUES(?,?,'r.csv','me','2026')", n, MONTH)
        ask = lambda base, link: report_builder.execute(self.home, json.dumps(dict(model=base, relationship=link, rows=['sub', 'ref.original'], values=[dict(field='_rows', op='count'), dict(field='aed', op='sum')])))['rows']
        for base, link in (('offset', 'offset_reissue'), ('exception', 'open_reissue'), ('opening_lines', 'opening_reissue')):
            whole, preview = ask(base, link), report_builder.relation_preview(self.home, link)
            with mock.patch.object(report_builder, 'PART', 7):
                self.assertEqual((ask(base, link), report_builder.relation_preview(self.home, link)), (whole, preview))
            self.assertTrue(base == 'opening_lines' or any(x[1] for x in whole), base)
        # A number with and without its airline code is one ticket for this equation: the join would count lines twice.
        put_lines(self.home, 'ticket_link', 2, [('1760000000077', '0000000900'), ('0000000077', '0000000901')])
        twice = dict(left='doc', right='reissued', left_transform='suffix10', right_transform='suffix10')
        for part in (7, 10 ** 6):
            with mock.patch.object(report_builder, 'PART', part):
                ask('offset', 'offset_reissue')
                with self.assertRaisesRegex(ValueError, 'duplicates after transformation'):
                    report_builder.relation_preview(self.home, 'offset_reissue', twice)
        put_lines(self.home, 'ticket_link', 3, [(' 1760000000077', '0000000902')])
        with self.assertRaisesRegex(ValueError, 'duplicates after transformation'):
            report_builder.relation_preview(self.home, 'offset_reissue')


class Indexes(Home):
    def test_those_of_an_earlier_version_are_made_anew(self):
        self.scope('M164')
        self.item('0000000001', '5')
        with closing(offsets.connect(self.home)) as c:
            now = dict(c.execute("SELECT name,sql FROM sqlite_master WHERE type='index' AND tbl_name='item' AND sql IS NOT NULL").fetchall())
            with c:
                c.execute('DROP INDEX item_state'); c.execute('DROP INDEX item_long')
                c.execute('CREATE INDEX item_state ON item(state,sub,period)')
        with closing(pool.db(self.home)) as c:
            self.assertEqual(dict(c.execute("SELECT name,sql FROM sqlite_master WHERE type='index' AND tbl_name='item' AND sql IS NOT NULL").fetchall()), now)
            self.assertLessEqual(set(pool.INDEXES), set(now))

    def test_lines_by_remark(self):
        """The lines with a remark come from their own index, the others are what is left of the month."""
        r = random.Random(6)
        self.scope('M164', 'M692')
        with closing(pool.db(self.home)) as c, c:
            for i in range(400):
                pool.insert(c, r.choice(('M164', 'M692')), r.choice(('2026-08', MONTH)), 'SLP', f'{i:010d}', '', '', 'AED', 1, r.choice((5, -3.21, .01)), 'x', i, r.choice(('open', 'open', 'pending', 'offset')), tag='Sale')
            for uid, in c.execute('SELECT line_uid FROM item').fetchall():
                c.execute('UPDATE item SET remarks=? WHERE line_uid=?', (r.choice(('', '', '  ', 'Under review', 'under review', ' Under review ', 'Ready', 'ready ')), uid))
            for sub in ('', 'M692'):
                want = [[*x[:2], x[2] or '(Blank)', x[3], x[4]] for x in c.execute("SELECT sub,period,trim(remarks) t,count(*),sum(CAST(round(aed*100) AS INTEGER)) FROM item WHERE state IN ('open','pending') AND ? IN ('',sub) GROUP BY sub,period,t ORDER BY sub,period,t", (sub,))]
                self.assertEqual([[*x[:4], int(x[4] * 100)] for x in reports.remarks_month(c, sub)], want)
            plain = "state IN ('open','pending') AND trim(remarks)=? COLLATE NOCASE"
            for remark in ('Under review', 'READY', 'nothing'):
                more, args = tagging.condition(remark, line='')
                self.assertEqual(c.execute(f"SELECT group_concat(id) FROM (SELECT id FROM item WHERE state IN ('open','pending'){more} ORDER BY id)", args).fetchone()[0], c.execute(f'SELECT group_concat(id) FROM (SELECT id FROM item WHERE {plain} ORDER BY id)', (remark,)).fetchone()[0])
                self.assertIn('INDEX item_remark', ' '.join(x[3] for x in c.execute(f"EXPLAIN QUERY PLAN SELECT id FROM item WHERE +state IN ('open','pending'){more}", args)))
            self.assertEqual({t for t, _ in accounts.unlisted(c)}, {x[2] for x in reports.remarks_month(c, '')} - {'(Blank)'} - {t for t in {x[2] for x in reports.remarks_month(c, '')} if t.casefold() in {x['text'].casefold() for x in accounts.remarks(c)}})
        blank = pool.list_rows(self.home, pending=False, remark='(Blank)')['total']
        with closing(pool.db(self.home)) as c:
            self.assertEqual(blank, sum(x[3] for x in reports.remarks_month(c, '') if x[2] == '(Blank)'))

    def test_a_page_and_a_document_read_no_more_than_they_show(self):
        self.scope('M164', 'M692')
        with closing(pool.db(self.home)) as c, c:
            for i in range(400):
                pool.insert(c, ('M164', 'M692')[i % 2], MONTH, 'SLP', f'{i:010d}', '', '', 'AED', 1, 1, 'x', i, 'open' if i % 3 else 'offset', tag='Sale')
        asked, open_db = [], pool.db

        def watched(home):
            c = open_db(home)
            c.set_trace_callback(asked.append)
            return c
        with closing(open_db(self.home)) as c:
            plan = lambda sql, *args: ' '.join(r[3] for r in c.execute('EXPLAIN QUERY PLAN ' + sql, args))

            def plans(**q):
                """Of the questions about lines a list asks."""
                asked.clear()
                with mock.patch.object(pool, 'db', watched):
                    found = pool.list_rows(self.home, pending=False, **q)
                return found['total'], [plan(sql) for sql in asked if re.match('SELECT .* FROM item WHERE', sql)]
            total, (counted, shown) = plans()
            self.assertEqual((total, 'COVERING INDEX item_state' in counted, 'TEMP B-TREE' in shown), (266, True, False), (counted, shown))
            for doc in ('0000000005', '1760000000005'):
                total, found = plans(doc=doc)
                self.assertEqual(total, 1)
                self.assertFalse([x for x in found if re.search('SCAN item(?! USING)', x)], doc)
            total, found = plans(sub='M692')
            self.assertEqual((total, [x for x in found if 'sub=?' not in x]), (133, []))
            self.assertIn('COVERING INDEX item_state', plan("SELECT count(*),sum(CAST(round(aed*100) AS INTEGER)) FROM item WHERE state IN ('open','pending')"))
            self.assertIn('COVERING INDEX item_reco_scope', plan("SELECT group_concat(doc,char(10)) FROM item WHERE sub=? AND state IN ('open','pending')", 'M164'))
            self.assertIn('INDEX item_long', plan('SELECT id FROM item WHERE length(doc)>=13 AND substr(doc,-10)=?', '0000000001'))
