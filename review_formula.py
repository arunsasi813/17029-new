"""Formulas as in Excel over the lines of the input files, for the comparisons of the Input File Review.

    =SUMIFS(SLP[Amount in Default Currency], SLP[JV Source], "PGE Invoice")
    =SUM(OF[Accounted Value]) - SUMIFS(OF[Accounted Value], OF[Batch Source], "Spreadsheet")
    =SUM(IF(LEFT(OF[Document Number], 3) = "176", OF[Accounted Value], 0))

A file is named as Excel names a table, and its column stands in brackets. The name of the file can be left out where only one file has the
column. A formula is read into a tree (parse) and the tree is written as SQL for DuckDB: total() for the amount of a side, keys() for what a
line is matched by. Only what is listed here becomes SQL, columns by their place and texts as literals, so a formula can do nothing else.

What is as in Excel: the functions, the order of the operators, criteria such as "<>PGE*" or ">=100", and that capital letters make no
difference. What is not: the cells of a file are texts. One that looks like a number counts as one where a number is needed. A cell that is
added up and is not a number is counted, so that the screen can say so (Total.lost); Excel would leave it out without a word.
"""
import difflib
import re
from decimal import Decimal

NUM = 'DECIMAL(28,8)'  # every number: eight decimals, as many as a rate has
TABLES = {'OF': 'OF', 'SLP': 'SLP', 'CCD': 'CCD', 'EXCHANGE': 'Exchange'}  # name in capitals: as it is written
_PLAIN = "replace(replace(x,',',''),' ','')"
MACROS = (  # A cell as a number, 1,234.50 and (12.00) too. DuckDB reads one of up to 18 digits a hundred times as quick as a longer one, so that is tried first.
    f"""CREATE OR REPLACE MACRO num(x) AS CASE WHEN x IS NULL OR x='' OR regexp_matches(x,'[A-Za-z_]') THEN NULL ELSE coalesce(CAST(try_cast(x AS DECIMAL(18,8)) AS {NUM}),
        CASE WHEN regexp_full_match(x,'[+-]?[0-9]{{1,18}}') THEN CAST(try_cast(x AS BIGINT) AS {NUM})
             WHEN regexp_full_match({_PLAIN},'[+-]?([0-9]{{1,16}}([.][0-9]{{0,2}})?|[.][0-9]{{1,2}})') THEN CAST(try_cast({_PLAIN} AS DECIMAL(18,2)) AS {NUM})
             WHEN regexp_full_match({_PLAIN},'[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)') THEN try_cast({_PLAIN} AS {NUM})
             WHEN regexp_full_match({_PLAIN},'[(]([0-9]+([.][0-9]*)?|[.][0-9]+)[)]') THEN -try_cast({_PLAIN}[2:-2] AS {NUM}) END) END""",
)
CONSTANTS = {'SUB': 'the subnominal of the review, for example M164', 'ACCOUNT': 'its account in SLP3209, for example 17029-164', 'PERIOD': 'its month, for example 2026-09'}
FUNCTIONS = (  # for the screen: (name, how it is written, what it does)
    ('SUM', 'SUM(SLP[Amount])', 'Adds a column up. A calculation on each line is possible too: SUM(SLP[Amount] * 2)'),
    ('SUMIFS', 'SUMIFS(SLP[Amount], SLP[JV Source], "PGE Invoice")', 'Adds up the lines that meet every condition. Conditions: "text", "<>text", "PGE*", ">=100"'),
    ('SUMIF', 'SUMIF(SLP[JV Source], "PGE*", SLP[Amount])', 'The same with one condition, which comes first'),
    ('SUMPRODUCT', 'SUMPRODUCT((SLP[JV Source]="PGE Invoice") * SLP[Amount])', 'Multiplies for each line and adds up'),
    ('COUNTIFS', 'COUNTIFS(OF[Batch Source], "RAPID")', 'Counts the lines that meet every condition'),
    ('COUNTA', 'COUNTA(OF[Invoice Number])', 'Counts the lines where the column is not empty. COUNT counts numbers'),
    ('IF', 'SUM(IF(OF[Currency]="AED", OF[Entered Value], 0))', 'Chooses for each line, or between two totals'),
    ('AND, OR, NOT', 'IF(AND(OF[Currency]="AED", OF[Category]<>"Manual"), …)', 'Joins conditions'),
    ('LEFT, RIGHT, MID, LEN', 'LEFT(SLP[Other Reference], 3)', 'A part of a text, and its length'),
    ('TRIM, UPPER, SUBSTITUTE', 'SUBSTITUTE(OF[Invoice Number], "/", "")', 'Changes a text'),
    ('SEARCH', 'ISNUMBER(SEARCH("ccd", SLP[Other Reference]))', 'Whether a text is found in another'),
    ('ABS, ROUND, MIN, MAX', 'ROUND(SUM(SLP[Amount]), 2)', 'Of one line or of totals'),
    ('&', 'OF[Invoice Number] & "-" & OF[Currency]', 'Puts texts together'),
)
SUMS = {'SUM', 'SUMIF', 'SUMIFS', 'SUMPRODUCT', 'COUNT', 'COUNTA', 'COUNTIF', 'COUNTIFS'}
ALONE = {'IF', 'AND', 'OR', 'NOT', 'LEFT', 'RIGHT', 'MID', 'LEN', 'UPPER', 'LOWER', 'TRIM', 'VALUE', 'SUBSTITUTE', 'CONCAT', 'CONCATENATE', 'SEARCH', 'ISNUMBER', 'ISBLANK', 'ABS', 'ROUND', 'MIN', 'MAX'}
LONGEST, DEEPEST, LEVELS = 4000, 60, 150  # characters; brackets and functions inside each other; levels of the tree, one for each + in a row
TOKEN = re.compile(r'''(?P<space>\s+)|(?P<number>\d+(?:\.\d*)?|\.\d+)|(?P<text>"(?:[^"]|"")*")|(?P<column>(?:(?P<table>[A-Za-z][A-Za-z0-9_]*(?:\s+IT)?)\s*)?\[\s*@?(?P<name>[^\[\]]*)\])
    |(?P<word>[A-Za-z][A-Za-z0-9_.]*)|(?P<sign><>|<=|>=|[-+*/&=<>(),;%])''', re.X | re.I)


class Wrong(ValueError):
    """What is wrong with a formula, and at which character of it."""

    def __init__(self, text, at=0):
        super().__init__(text)
        self.at = at


class Node:
    __slots__ = ('kind', 'at', 'value', 'args')

    def __init__(self, kind, at, value=None, args=()):
        self.kind, self.at, self.value, self.args = kind, at, value, list(args)


def lit(text):
    return "'" + str(text).replace('\0', '').replace("'", "''") + "'"


# ---- reading a formula -------------------------------------------------------------------------------

def _tokens(text):
    text = str(text or '').translate({0x201c: '"', 0x201d: '"', 0x2019: "'", 0xa0: ' ', 0x2212: '-'})  # as mail and Word write them
    if len(text) > LONGEST:
        raise Wrong(f'A formula can have {LONGEST:,} characters at most.')
    out, at = [], 0
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            c = text[at]
            raise Wrong({'"': 'A text is not closed: a " is missing.', '[': 'A column is not closed: a ] is missing.', '^': 'Powers (^) are not possible here.', "'": 'Write a text in double quotes, "like this".'}.get(c, f'"{c}" is not understood here.'), at)
        if m.lastgroup != 'space' and not m['space']:
            kind = next(k for k in ('number', 'text', 'column', 'word', 'sign') if m[k] is not None)
            value = dict(number=lambda: Decimal(m['number']), text=lambda: m['text'][1:-1].replace('""', '"'), column=lambda: (' '.join((m['table'] or '').split()), ' '.join(m['name'].split())),
                         word=lambda: m['word'].upper(), sign=lambda: ',' if m['sign'] == ';' else m['sign'])[kind]()
            out.append((kind, value, at))
        at = m.end()
    out.append(('end', None, len(text)))
    return out, text


class _Reader:
    """The order of the operators as in Excel, weakest first: comparison, &, + and -, * and /, %, a sign before a number."""
    ORDER = (('=', '<>', '<', '>', '<=', '>='), ('&',), ('+', '-'), ('*', '/'))

    def __init__(self, text):
        self.tokens, self.text = _tokens(text)
        self.i = self.deep = 0

    def next(self):
        self.i += 1
        return self.tokens[self.i - 1]

    def sees(self, *signs):
        kind, value, _ = self.tokens[self.i]
        return kind == 'sign' and value in signs

    def expect(self, sign, why):
        if not self.sees(sign):
            raise Wrong(why, self.tokens[self.i][2])
        self.i += 1

    def whole(self):
        if self.sees('='):
            self.i += 1
        if self.tokens[self.i][0] == 'end':
            raise Wrong('Enter a formula.')
        out = self.level(0)
        if self.tokens[self.i][0] != 'end':
            kind, value, at = self.tokens[self.i]
            raise Wrong('One ) too many.' if value == ')' else 'Something is missing before this: an operator such as + or a comma.' if kind != 'sign' else f'"{value}" is not expected here.', at)
        return out

    def list(self):
        """Several expressions with commas between them, for what lines are matched by."""
        if self.sees('='):
            self.i += 1
        out = [self.level(0)]
        while self.sees(','):
            self.i += 1
            out.append(self.level(0))
        if self.tokens[self.i][0] != 'end':
            raise Wrong('Put a comma between the columns.', self.tokens[self.i][2])
        return out

    def level(self, n):
        if n == len(self.ORDER):
            return self.signed()
        left = self.level(n + 1)
        while self.sees(*self.ORDER[n]):
            _, op, at = self.next()
            left = Node('op', at, op, (left, self.level(n + 1)))
        return left

    def signed(self):
        self.deep += 1
        if self.deep > DEEPEST:  # every bracket, function and sign comes by here
            raise Wrong('The formula is nested too deeply.', self.tokens[self.i][2])
        if self.sees('-', '+'):
            _, sign, at = self.next()
            inner = self.signed()
            self.deep -= 1
            return Node('minus', at, None, (inner,)) if sign == '-' else inner
        out = self.single()
        self.deep -= 1
        while self.sees('%'):
            _, _, at = self.next()
            out = Node('op', at, '/', (out, Node('number', at, Decimal(100))))
        return out

    def single(self):
        kind, value, at = self.next()
        if kind in ('number', 'text'):
            return Node(kind, at, value)
        if kind == 'column':
            return Node('column', at, value)
        if kind == 'word':
            if value in ('TRUE', 'FALSE') and not self.sees('('):
                return Node('truth', at, value == 'TRUE')
            if value in CONSTANTS and not self.sees('('):
                return Node('constant', at, value)
            if not self.sees('('):
                if value in TABLES:
                    raise Wrong(f'Say which column of {TABLES[value]} is meant, in brackets: {TABLES[value]}[…].', at)
                raise Wrong(f'"{value}" is not known. Write a text in double quotes, a column in brackets, a function with (.', at)
            if value not in SUMS and value not in ALONE:
                near = difflib.get_close_matches(value, SUMS | ALONE, 1, .5)
                raise Wrong(f'The function {value} is not available here.' + (f' Is {near[0]} meant?' if near else ''), at)
            self.i += 1
            args = []
            if not self.sees(')'):
                args.append(self.level(0))
                while self.sees(','):
                    self.i += 1
                    args.append(self.level(0))
            self.expect(')', f'A ) is missing: {value}( is not closed.')
            return Node('call', at, value, args)
        if kind == 'sign' and value == '(':
            inner = self.level(0)
            self.expect(')', 'A ) is missing.')
            return inner
        raise Wrong('The formula ends too early.' if kind == 'end' else 'Something is missing before the comma.' if value == ',' else 'Something is missing inside the brackets.' if value == ')' else f'Something is missing before "{value}".', at)


def _checked(node):
    """A tree that is not too deep to be worked through step by step."""
    level = [node]
    for _ in range(LEVELS):
        level = [a for n in level for a in n.args]
        if not level:
            return node
    raise Wrong('The formula is too long: it puts too many amounts together.')


def parse(text):
    return _checked(_Reader(text).whole())


# ---- columns -----------------------------------------------------------------------------------------

class Columns:
    """The columns of the files: {table: {name: (SQL, whether it is a number)}}. Any column of a file that is not among them is taken as it
    is with away: the caller then says that the file is missing."""

    def __init__(self, tables, away=False):
        self.away = {*TABLES} - {*tables} if away else set()
        self.names = {t: {n: x for n, x in cols.items()} for t, cols in tables.items()}
        self.find = {t: {n.casefold(): n for n in cols} for t, cols in tables.items()}

    def table(self, name, at):
        t = {'EXCHANGE IT': 'EXCHANGE'}.get(name.upper(), name.upper())
        if t not in TABLES:
            raise Wrong(f'"{name}" is none of the files. They are called {", ".join(TABLES.values())}.', at)
        return t

    def get(self, node):
        """(table, name as in the file, SQL, whether it is a number) of a column."""
        table, name = node.value
        low = name.casefold()
        if not name:
            raise Wrong('Name the column inside the brackets.', node.at)
        if table:
            t = self.table(table, node.at)
            if t in self.away:
                return t, name, 'NULL', False
            if low not in self.find.get(t, {}):
                near = difflib.get_close_matches(low, self.find.get(t, {}), 1, .6)
                raise Wrong(f'{TABLES[t]} has no column "{name}".' + (f' Is "{self.find[t][near[0]]}" meant?' if near else ''), node.at)
        else:
            have = [t for t, names in self.find.items() if low in names]
            if len(have) != 1:
                raise Wrong(f'No file has a column "{name}".' if not have else f'"{name}" is in {" and ".join(TABLES[t] for t in have)}. Write which one is meant, for example {TABLES[have[0]]}[{name}].', node.at)
            t = have[0]
        n = self.find[t][low]
        return (t, n, *self.names[t][n])


# ---- one line at a time ------------------------------------------------------------------------------

class _Lines:
    """Writes the part of a formula that is about single lines as SQL. Each of its methods gives (SQL, kind): cell, a text from a file that
    may be a number; number; text; truth."""

    def __init__(self, columns, words):
        self.columns, self.words = columns, words  # words: what the constants stand for
        self.tables, self.used = {}, []            # {table: where it came first}, [(table, column)]

    def number(self, node):
        return self.as_number(*self.write(node))

    @staticmethod
    def as_number(sql, kind):
        return sql if kind == 'number' else f'CAST(CASE WHEN {sql} THEN 1 ELSE 0 END AS {NUM})' if kind == 'truth' else f'num({sql})'

    @staticmethod
    def as_text(sql, kind):
        return f"coalesce({sql},'')" if kind in ('cell', 'text') else f"CASE WHEN {sql} THEN 'TRUE' ELSE 'FALSE' END" if kind == 'truth' else f"coalesce(regexp_replace(CAST({sql} AS VARCHAR),'[.]?0+$',''),'')"

    def text(self, node):
        return self.as_text(*self.write(node))

    def truth(self, node):
        sql, kind = self.write(node)
        return sql if kind == 'truth' else f'(coalesce({self.as_number(sql, kind)},0)<>0)'

    def compare(self, op, a, b):
        (x, kx), (y, ky) = a, b
        if 'number' in (kx, ky) or kx == ky == 'truth':
            x, y = self.as_number(x, kx), self.as_number(y, ky)
            return f'({x} IS NOT DISTINCT FROM {y})' if op == '=' else f'({x} IS DISTINCT FROM {y})' if op == '<>' else f'coalesce({x}{op}{y},false)'
        return f'(lower({self.as_text(x, kx)}){op}lower({self.as_text(y, ky)}))'

    def write(self, node):
        return getattr(self, '_' + node.kind)(node)

    def _number(self, node):
        return f"CAST({lit(format(node.value, 'f'))} AS {NUM})", 'number'

    def _text(self, node):
        return lit(node.value), 'text'

    def _truth(self, node):
        return ('true' if node.value else 'false'), 'truth'

    def _constant(self, node):
        return lit(self.words.get(node.value, '')), 'text'

    def _column(self, node):
        t, name, sql, number = self.columns.get(node)
        self.tables.setdefault(t, node.at)
        if (t, name) not in self.used:
            self.used.append((t, name))
        return sql, 'number' if number else 'cell'

    def _minus(self, node):
        return f'(-{self.number(node.args[0])})', 'number'

    def _op(self, node):
        a, b = node.args
        if node.value == '&':
            return f'({self.text(a)}||{self.text(b)})', 'text'
        if node.value in _Reader.ORDER[0]:
            return self.compare(node.value, self.write(a), self.write(b)), 'truth'
        x, y = self.number(a), self.number(b)
        if node.value in '+-':
            return f'({x}{node.value}{y})', 'number'
        if node.value == '*':
            return f'try_cast(CAST({x} AS DOUBLE)*CAST({y} AS DOUBLE) AS {NUM})', 'number'
        return f'try_cast(CAST({x} AS DOUBLE)/nullif(CAST({y} AS DOUBLE),0) AS {NUM})', 'number'

    def _call(self, node):
        name, args = node.value, node.args
        if name in SUMS:
            raise Wrong(f'{name} cannot stand inside another sum.', node.at)
        count = {'IF': (2, 3), 'AND': (1, 30), 'OR': (1, 30), 'NOT': (1, 1), 'LEFT': (1, 2), 'RIGHT': (1, 2), 'MID': (3, 3), 'SUBSTITUTE': (3, 3), 'CONCAT': (1, 30), 'CONCATENATE': (1, 30), 'SEARCH': (2, 2), 'ROUND': (1, 2), 'MIN': (1, 30), 'MAX': (1, 30)}.get(name, (1, 1))
        _count(node, *count)
        if name == 'IF':
            chosen = [self.write(a) for a in args[1:]] or [('NULL', 'number')]
            if len(chosen) == 1:
                chosen.append((f'CAST(0 AS {NUM})', 'number') if chosen[0][1] != 'text' else ("''", 'text'))
            texts = any(k == 'text' for _, k in chosen) or all(k == 'cell' for _, k in chosen)
            if texts:
                kind = 'cell' if all(k == 'cell' for _, k in chosen) else 'text'
                one, two = (s if kind == 'cell' else self.as_text(s, k) for s, k in chosen)
            else:
                kind = 'truth' if all(k == 'truth' for _, k in chosen) else 'number'
                one, two = (s if kind == 'truth' else self.as_number(s, k) for s, k in chosen)
            return f'CASE WHEN {self.truth(args[0])} THEN {one} ELSE {two} END', kind
        if name in ('AND', 'OR'):
            return '(' + f' {name} '.join(map(self.truth, args)) + ')', 'truth'
        if name == 'NOT':
            return f'(NOT {self.truth(args[0])})', 'truth'
        if name in ('LEFT', 'RIGHT'):
            return f"{name.lower()}({self.text(args[0])},{self._whole(args[1]) if len(args) > 1 else 1})", 'text'
        if name == 'MID':
            return f'substr({self.text(args[0])},greatest({self._whole(args[1])},1),{self._whole(args[2])})', 'text'
        if name in ('UPPER', 'LOWER', 'TRIM'):
            return f'{name.lower()}({self.text(args[0])})', 'text'
        if name == 'LEN':
            return f'CAST(length({self.text(args[0])}) AS {NUM})', 'number'
        if name == 'SUBSTITUTE':
            return f"replace({','.join(map(self.text, args))})", 'text'
        if name in ('CONCAT', 'CONCATENATE'):
            return '(' + '||'.join(map(self.text, args)) + ')', 'text'
        if name == 'SEARCH':
            return f'CAST(nullif(strpos(lower({self.text(args[1])}),lower({self.text(args[0])})),0) AS {NUM})', 'number'
        if name == 'ISNUMBER':
            return f'({self.number(args[0])} IS NOT NULL)', 'truth'
        if name == 'ISBLANK':
            return f"({self.text(args[0])}='')", 'truth'
        if name in ('MIN', 'MAX'):
            return f"{'least' if name == 'MIN' else 'greatest'}({','.join(map(self.number, args))})", 'number'
        x = self.number(args[0])
        return (f'abs({x})' if name == 'ABS' else f'round({x},{self._places(args)})' if name == 'ROUND' else x), 'number'  # VALUE: the number itself

    def _whole(self, node):
        return f'greatest(CAST(coalesce({self.number(node)},0) AS INTEGER),0)'

    @staticmethod
    def _places(args):
        return _places(args)

    def meets(self, node, wish):
        """SQL: whether a column (or what is worked out from it) meets a criterion as SUMIFS takes them."""
        value = self.write(node)
        if wish.kind == 'number' or wish.kind == 'minus' and wish.args[0].kind == 'number':
            return self.compare('=', value, self.write(wish))
        said = self.constant(wish)
        op, rest = re.fullmatch(r'(?s)(<>|<=|>=|=|<|>)?(.*)', said).groups()
        op, rest = op or '=', rest.strip()
        amount = Decimal(rest.replace(',', '')) if re.fullmatch(r'[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?', rest) else None
        if op not in ('=', '<>'):
            if amount is None:
                return self.compare(op, (self.as_text(*value), 'text'), (lit(rest), 'text'))
            return self.compare(op, value, (f"CAST({lit(format(amount, 'f'))} AS {NUM})", 'number'))
        shown = f'lower({self.as_text(*value)})'
        if re.search(r'(?<!~)[*?]', rest):
            like = re.sub(r'~([*?~])|([*?%_\\])', lambda m: m[1] and ('\\' + m[1] if m[1] == '\\' else m[1]) or {'*': '%', '?': '_'}.get(m[2], '\\' + m[2]), rest.lower())
            same = f"({shown} LIKE {lit(like)} ESCAPE '\\')"
        else:
            same = f'({shown}={lit(re.sub(r"~([*?~])", r"\1", rest).lower())})'
            if amount is not None and not re.match(r'[+-]?0\d', rest):  # 100 finds 100.00 too, but 0101 is a reference
                same = f"({same} OR {self.compare('=', value, (f'CAST({lit(format(amount, "f"))} AS {NUM})', 'number'))})"
        return same if op == '=' else f'(NOT {same})'

    def constant(self, node):
        """The text of a criterion: texts, numbers and SUB, ACCOUNT, PERIOD, put together with &."""
        if node.kind == 'text':
            return node.value
        if node.kind == 'number':
            return format(node.value, 'f')
        if node.kind == 'constant':
            return self.words.get(node.value, '')
        if node.kind == 'op' and node.value == '&':
            return ''.join(map(self.constant, node.args))
        raise Wrong('A condition is a text in double quotes, such as "PGE Invoice" or ">=100". Use SUM(IF(…)) to compare two columns.', node.at)


def _count(node, least, most):
    n = len(node.args)
    if not least <= n <= most:
        raise Wrong(f'{node.value} takes {least if least == most else f"{least} to {most}" if most < 30 else f"{least} or more"} value{"" if least == most == 1 else "s"}, not {n}.', node.at)


def _places(args):
    if len(args) < 2:
        return 0
    if args[1].kind != 'number' or args[1].value != int(args[1].value) or args[1].value > 8:
        raise Wrong('ROUND takes a number of decimals from 0 to 8.', args[1].at)
    return int(args[1].value)


# ---- totals ------------------------------------------------------------------------------------------

class Sum:
    """One sum of a formula: of the lines of table that meet where, the values value. count: it counts lines, so no value can be lost."""

    def __init__(self, table, value, where, cell, listed, count=False):
        self.table, self.value, self.where, self.count = table, value, where, count
        self.cell = cell        # SQL of the text a value is read from, '' for one that is worked out
        self.listed = listed    # whether every line that meets where is one of its lines, also with the value 0
        self.times = None       # what the sum is multiplied with in the total, None when that is not simply so

    def sql(self):
        return f"CAST(coalesce({'count(*)' if self.count else f'sum({self.value})'} FILTER (WHERE {self.where}),0) AS {NUM})"

    def lines(self):
        """SQL: whether a line belongs to the sum."""
        return f'({self.where})' if self.listed else f'({self.where} AND coalesce({self.value},0)<>0)'

    def lost(self):
        """SQL: whether a line belongs to it, but what it holds is not a number."""
        return 'false' if self.count or not self.cell else f"({self.where} AND {self.value} IS NULL{f' AND {self.cell}<>' + chr(39) * 2 if self.cell != 'NULL' else ''})"


class Total:
    """A formula that gives one amount. sums: the Sum objects in it; used: the columns it reads, [(table, name)]."""

    def __init__(self, text, columns, words):
        self.text, self.columns, self.words, self.sums, self.used = str(text or '').strip(), columns, words, [], []
        tree = parse(text)
        self.shape = self._write(tree)
        if not self.sums:
            raise Wrong('The formula reads no file. Use for example SUM(SLP[Amount in Default Currency]).')
        self._times(tree, Decimal(1), iter(self.sums))
        self.tables = list(dict.fromkeys(s.table for s in self.sums))

    def sql(self, one):
        """The amount as SQL. one(sum): how each sum is written."""
        return self.shape([one(s) for s in self.sums])

    # Each step gives a function that puts its SQL together from the SQL of the sums, in their order.
    def _write(self, node):
        if node.kind == 'number':
            text = f"CAST({lit(format(node.value, 'f'))} AS {NUM})"
            return lambda sums: text
        if node.kind == 'minus':
            inner = self._write(node.args[0])
            return lambda sums: f'(-{inner(sums)})'
        if node.kind == 'op' and node.value in '+-*/':
            a, b, op = self._write(node.args[0]), self._write(node.args[1]), node.value
            if op in '+-':
                return lambda sums: f'({a(sums)}{op}{b(sums)})'
            if op == '*':
                return lambda sums: f'try_cast(CAST({a(sums)} AS DOUBLE)*CAST({b(sums)} AS DOUBLE) AS {NUM})'
            return lambda sums: f'try_cast(CAST({a(sums)} AS DOUBLE)/nullif(CAST({b(sums)} AS DOUBLE),0) AS {NUM})'
        if node.kind == 'call' and node.value in SUMS:
            made = [self._sum(node, args) for args in self._parts(node)]
            at = range(len(self.sums), len(self.sums) + len(made))
            self.sums += made
            return lambda sums: '(' + '+'.join(sums[i] for i in at) + ')'
        if node.kind == 'call' and node.value in ('ABS', 'ROUND', 'MIN', 'MAX'):
            _count(node, 1, dict(ABS=1, ROUND=2).get(node.value, 30))
            if node.value == 'ROUND':
                inner, places = self._write(node.args[0]), _places(node.args)
                return lambda sums: f'round({inner(sums)},{places})'
            inner, name = [self._write(a) for a in node.args], dict(ABS='abs', MIN='least', MAX='greatest')[node.value]
            return lambda sums: f"{name}({','.join(f(sums) for f in inner)})"
        if node.kind == 'call' and node.value == 'IF':
            _count(node, 2, 3)
            test, yes, no = node.args[0], self._test(node.args[0]), None
            chosen = [self._write(a) for a in node.args[1:]]
            return lambda sums: f"CASE WHEN {yes(sums)} THEN {chosen[0](sums)} ELSE {chosen[1](sums) if len(chosen) > 1 else f'CAST(0 AS {NUM})'} END"
        if node.kind == 'column':
            _, name, _, _ = self.columns.get(node)
            raise Wrong(f'[{name}] stands for many lines. Put it into a sum, for example SUM({TABLES[self.columns.get(node)[0]]}[{name}]).', node.at)
        if node.kind == 'call':
            raise Wrong(f'{node.value} works on single lines. Use it inside a sum: SUM({node.value}(…)).', node.at)
        raise Wrong('An amount is expected here.', node.at)

    def _test(self, node):
        if node.kind == 'op' and node.value in _Reader.ORDER[0]:
            a, b, op = self._write(node.args[0]), self._write(node.args[1]), node.value
            return lambda sums: f'({a(sums)}{op}{b(sums)})'
        raise Wrong('Compare two amounts here, for example SUM(…) > 0.', node.at)

    def _parts(self, node):
        if node.value == 'SUM':  # SUM(a, b) adds up both
            _count(node, 1, 30)
            return [[a] for a in node.args]
        return [node.args]

    def _sum(self, node, args):
        name, lines = node.value, _Lines(self.columns, self.words)
        where, value, plain = ['true'], None, None
        if name in ('SUMIFS', 'COUNTIFS'):
            first = 1 if name == 'SUMIFS' else 0
            if len(args) < first + 2 or (len(args) - first) % 2:
                raise Wrong(f"{name} takes {'the column to add up, then ' if first else ''}pairs of a column and its condition: {next(f[1] for f in FUNCTIONS if f[0] == name)}.", node.at)
            plain = args[0] if first else None
            where = [lines.meets(args[i], args[i + 1]) for i in range(first, len(args), 2)]
        elif name in ('SUMIF', 'COUNTIF'):
            _count(node, 2, 3 if name == 'SUMIF' else 2)
            plain = None if name == 'COUNTIF' else args[2] if len(args) == 3 else args[0]
            where = [lines.meets(args[0], args[1])]
        elif name == 'SUMPRODUCT':
            _count(node, 1, 30)
            plain = args[0]
            for a in args[1:]:
                plain = Node('op', a.at, '*', (plain, a))
        else:
            if name != 'SUM':
                _count(node, 1, 1)
            plain = args[0]
        if name == 'COUNTA':
            where = [f"{lines.text(plain)}<>''"]
        elif name == 'COUNT':
            where = [f'{lines.number(plain)} IS NOT NULL']
        elif plain is not None:
            value, kind = lines.write(plain)
            cell = f"coalesce({value},'')" if kind == 'cell' else 'NULL' if plain.kind == 'column' else ''
            value = lines.as_number(value, kind)
        if len(lines.tables) != 1:
            if not lines.tables:
                raise Wrong(f'{name} reads no column.', node.at)
            (a, _), (b, at) = list(lines.tables.items())[:2]
            raise Wrong(f'One sum can read one file only, not {TABLES[a]} and {TABLES[b]}. Add or subtract two sums instead.', at)
        self.used += [u for u in lines.used if u not in self.used]
        count = name.startswith('COUNT')
        return Sum(next(iter(lines.tables)), value, ' AND '.join(where), '' if count else cell, count or name in ('SUMIFS', 'SUMIF') or plain.kind == 'column', count)

    def _times(self, node, by, sums):
        """What each sum counts with in the total, as far as the formula only adds, subtracts, and multiplies with numbers. The sums come in
        the order they were written in. by: None below something else, such as MAX."""
        if node.kind == 'call' and node.value in SUMS:
            for _ in self._parts(node):
                next(sums).times = by
        elif node.kind == 'minus':
            self._times(node.args[0], None if by is None else -by, sums)
        elif node.kind == 'op':
            a, b = node.args
            fixed = lambda x: x.value if x.kind == 'number' else -x.args[0].value if x.kind == 'minus' and x.args[0].kind == 'number' else None
            left = right = by if node.value in '+-' else None
            if by is not None and node.value == '-':
                right = -by
            elif by is not None and node.value == '*':
                left, right = (None if fixed(b) is None else by * fixed(b)), (None if fixed(a) is None else by * fixed(a))
            elif by is not None and node.value == '/' and fixed(b):
                left = by / fixed(b)
            self._times(a, left, sums)
            self._times(b, right, sums)
        elif node.kind == 'call':
            for a in node.args:
                self._times(a, by if node.value == 'ROUND' else None, sums)


class Keys:
    """What the lines of one side are matched by: one or more columns, or what is worked out from them. cells: [(heading, SQL)]"""

    def __init__(self, text, columns, words):
        self.text, reader = str(text or '').strip(), _Reader(text)
        parts, lines = reader.list(), _Lines(columns, words)
        if len(parts) > 6:
            raise Wrong('Match by six columns at most.')
        self.cells = []
        for i, node in enumerate(parts):
            sql = lines.text(_checked(node))
            end = parts[i + 1].at if i + 1 < len(parts) else len(reader.text)
            self.cells.append((columns.get(node)[1] if node.kind == 'column' else reader.text[_first(node):end].strip(' ,;=')[:40] or f'Key {i + 1}', f'upper(trim({sql}))'))
        if len(lines.tables) != 1:
            raise Wrong('Name a column to match by.' if not lines.tables else 'One side is matched by columns of one file.', 0 if not lines.tables else list(lines.tables.values())[1])
        self.table, self.used = next(iter(lines.tables)), lines.used


def _first(node):
    return min([node.at, *map(_first, node.args)])
