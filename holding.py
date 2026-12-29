"""The open lines that are kept for the posting of an entry.

Two kinds, both until the posting arrives from OF and clears them:

  in an entry       the lines an entry was generated from (tagging.item_account)
  for an entry      lines of the subnominal that receives a transfer, allocated to it (allocations.entry_kept)

The reconciliation, its proposals and the suggested matches leave them alone, and Manual Reco lists them only when asked to. Under
Entries > Options (switches.py) the first kind can be let go, and allocation as a whole be switched off.
"""
import switches

KEEP = 'entry-keep'
ALLOCATE = 'entry-allocate'
IN = "EXISTS(SELECT 1 FROM item_account a WHERE a.line_uid={0}line_uid AND a.entry<>'')"
FOR = "EXISTS(SELECT 1 FROM entry_kept k JOIN entry n ON n.id=k.entry WHERE k.line_uid={0}line_uid AND n.state='waiting')"


def _some(c, table, where=''):
    return c.execute(f'SELECT 1 FROM {table} {where} LIMIT 1').fetchone() is not None


def sql(c, line='item.'):
    """SQL: whether a line is kept, as the options are now. '0' when there is none, so that nobody looks for each line. line: its table, with the dot."""
    on, ways = switches.state(c), []
    if on[KEEP] and _some(c, 'item_account', "WHERE entry<>''"):
        ways.append(IN.format(line))
    if on[ALLOCATE] and _some(c, 'entry_kept'):
        ways.append(FOR.format(line))
    return f"({' OR '.join(ways)})" if ways else '0'


def busy(c, line='item.'):
    """SQL: a line that belongs to an entry in either way, whatever the options say: it cannot go into another one, be split or be amended."""
    return f'({IN.format(line)} OR {FOR.format(line)})' if _some(c, 'entry_kept') else IN.format(line)


def of(c, uid):
    """(entry, whether it is kept for the entry of another subnominal) of a line, ('', False) for none."""
    r = c.execute("SELECT entry FROM item_account WHERE line_uid=? AND entry<>''", (uid,)).fetchone()
    if r:
        return r[0], False
    r = c.execute("SELECT k.entry FROM entry_kept k JOIN entry n ON n.id=k.entry WHERE k.line_uid=? AND n.state='waiting'", (uid,)).fetchone()
    return (r[0], True) if r else ('', False)
