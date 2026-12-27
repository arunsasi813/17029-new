"""The screen Computations: what is worked out for the open lines of a subnominal, one subnominal after another, beside the other screens.

    reissue     the original ticket of the open lines            tickets.recalculate
    next        whether they are in the files of the next month  related.tag
    registers   what LG, RAF, Short / Over, Paid Seat and EMD hold for them  register_values.compute
    others      what other subnominals have open for them        other_subs.compute

A run (Run) is a list of steps, a computation of a subnominal each, in this order. It is a job of its own lane (jobs.py), so everything else
can be used meanwhile. Each step takes the locks of its subnominal and saves by itself: a step that cannot be done, because a file is missing,
says why and the run goes on. A subnominal somebody works on is tried again at the end. The run can be stopped after the step that is running.
"""
import logging
import tempfile
import time
from contextlib import closing

import computed
import coord
import coord_ops
import datastore
import emd
import engine as e
import linefiles
import other_subs
import pool
import register_values
import related
import sides
import stopping
import tickets
import workspace

# kind: (name, the part of features.py, the operation whose rights it needs)
KINDS = {'reissue': ('Reissues', 'pool.reissue', 'ticket-recalculate'), 'next': ('Next month tagging', 'pool.next', 'next-tag'), 'registers': ('Registers', 'pool.compute', 'values-run'),
         'others': ('Other subnominals', 'pool.others', 'compute-list')}
PATIENCE, PAUSE = 60, 3  # seconds: how long steps are tried again whose subnominal somebody else uses, and how often
WAITING, RUNNING, DONE, FAILED, STOPPED, NOFILE = 'waiting', 'running', 'done', 'failed', 'stopped', 'nofile'


# ---- how things stand -------------------------------------------------------------------------------

def _before(c):
    """{(kind, subnominal): dict(at, actor, month, last, said, uses)} of what an earlier version computed. It did not keep the last line."""
    out = {}
    for sub, month, actor, at in c.execute('SELECT sub,period,actor,max(at) FROM reissue_refresh GROUP BY sub') if _has(c, 'reissue_refresh') else ():
        out['reissue', sub] = dict(at=at[:16].replace('T', ' '), actor=actor, month=month, last=None, said='', uses='{}')
    for sub, month, actor, at in c.execute('SELECT sub,period,actor,max(at) FROM next_run GROUP BY sub'):
        out['next', sub] = dict(at=at[:16], actor=actor, month=month, last=None, said='', uses='{}')
    for r in c.execute('SELECT s.sub,s.last,s.uses,r.at,r.actor FROM value_set s JOIN value_run r ON r.id=s.run'):
        out['registers', r['sub']] = dict(at=r['at'], actor=r['actor'], month='', last=r['last'], said='', uses=r['uses'], here=True)  # its time is that of the PC
    return out


def _has(c, table):
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _reasons(kind, sub, r, month, tokens, now, later):
    """Why a computation is not up to date, as short sentences."""
    import json
    uses, out = json.loads(r['uses'] or '{}'), []
    if kind == 'next' and (r['month'] or '') < month:
        out.append(f'{month} comes next')
    if kind == 'next' and 'reissue' not in uses:
        out.append('linked tickets are not looked for yet')
    elif kind == 'next' and uses['reissue'] != tokens['reissue']:
        out.append('Reissue Pool changed')
    if kind == 'reissue' and uses and uses.get('reissue', '') != tokens['reissue']:
        out.append('Reissue Pool changed')
    if kind == 'registers':
        names = {**{k: x[0] for k, x in register_values.REGISTERS.items()}, 'reissue': 'Reissue Pool'}
        if changed := [name for k, name in names.items() if uses and uses.get(k, '') != tokens[k]]:
            out.append(f"{', '.join(changed)} changed")
    if kind == 'others':
        if uses and not uses.pop(other_subs.FORM, 0):
            out.append('the original ticket is not told apart yet')
        changed = sorted((s for s in {*uses, *now} if s != sub and uses.get(s) != now.get(s)), key=lambda s: (len(s), s))
        if changed:
            out.append(f"{', '.join(changed[:4])}{f' and {len(changed) - 4} more' if len(changed) > 4 else ''} changed")
    if later:
        out.append(f"{later:,} open line{'' if later == 1 else 's'} came later")
    return out


def listing(home, allowed=None, off=()):
    """The active subnominals a person works on, with each computation: dict(kinds, rows). A row: sub, last released month, and by kind
    state (never, late, ok), at, actor, said, month and why it is late."""
    kinds = {k: v for k, v in KINDS.items() if v[1] not in off}
    with closing(pool.db(home)) as c, closing(e.db(home)) as i, linefiles.choosing():
        c.execute('BEGIN')
        subs = [(r['sub'], r['last']) for r in c.execute('SELECT sub,last FROM scope WHERE active=1' + sides.only(c) + ' ORDER BY length(sub),sub') if allowed is None or r['sub'] in allowed]
        done = {**_before(c), **{k: dict(r) for k, r in computed.rows(c).items()}}
        emd.schema(i)
        register_values._schemas(i)
        tokens, now, came = register_values._tokens(i, c), other_subs.state(c) if 'others' in kinds else {}, {}

        def later(sub, last):
            if last is None:
                return 0
            if last not in came:
                came[last] = dict(c.execute("SELECT sub,count(*) FROM item WHERE id>? AND +state IN ('open','pending') AND doc<>'' GROUP BY sub", (last,)).fetchall())
            return came[last].get(sub, 0)
        rows = []
        for sub, last in subs:
            cells = {}
            for kind in kinds:
                r = done.get((kind, sub))
                if r is None:
                    cells[kind] = dict(state='never')
                    continue
                why = _reasons(kind, sub, r, pool.next_month(last), tokens, now, later(sub, r['last']))
                cells[kind] = dict(state='late' if why else 'ok', at=r['at'] if r.get('here') else computed.local(r['at']), actor=r['actor'], said=r['said'], month=r['month'], why='; '.join(why))
            rows.append(dict(sub=sub, last=last, next=pool.next_month(last), cells=cells))
        return dict(kinds=[[k, v[0]] for k, v in kinds.items()], rows=rows, unread=len(emd.unread(i)) if 'registers' in kinds else 0)


# ---- a run ------------------------------------------------------------------------------------------------

class Run:
    """What the bridge keeps of the last run of this window, also when the page is loaded anew."""

    def __init__(self, steps, options, actor):
        self.steps = [dict(sub=sub, kind=kind, state=WAITING, text='', seconds=None) for sub, kind in steps]
        self.options, self.actor, self.stop, self.began, self.ended = options, actor, False, time.time(), None

    def view(self):
        count = lambda state: sum(s['state'] == state for s in self.steps)
        return dict(steps=self.steps, total=len(self.steps), done=count(DONE), failed=count(FAILED), nofile=count(NOFILE), left=count(WAITING) + count(RUNNING), stopping=self.stop and self.ended is None, running=self.ended is None,
                    seconds=round((self.ended or time.time()) - self.began))


def plan(home, q, perms, allowed):
    """The steps somebody asks for: [(subnominal, kind)]. q: subs and kinds, lists separated by commas; only='late' leaves out what is up to date."""
    kinds = [k for k in KINDS if k in str(q.get('kinds') or '').split(',')]
    subs = list(dict.fromkeys(e.normalize_sub(s) for s in str(q.get('subs') or '').split(',') if s.strip()))
    if not kinds or not subs:
        raise ValueError('Tick at least one subnominal and one computation.')
    found = {r['sub']: r['cells'] for r in listing(home, allowed)['rows']}
    if lost := [s for s in subs if s not in found]:
        raise ValueError(f"{', '.join(lost[:5])} {'is' if len(lost) == 1 else 'are'} not among the active subnominals you work on here.")
    for sub in subs:
        workspace.require_scope(perms, sub)
    steps = [(sub, kind) for sub in subs for kind in kinds if q.get('only') != 'late' or found[sub][kind]['state'] != 'ok']
    if not steps:
        raise ValueError('Everything that is ticked is up to date.')
    return steps


def _step(b, sub, kind, options, say, kept):
    """One computation. Returns what it says about its result."""
    home, actor, more = b._data, b._actor, options['years']
    save = (lambda label, fn: b._sharing.run(label, fn)) if b._sharing else (lambda label, fn: fn())
    name, _, op = KINDS[kind]
    workspace.authorize(workspace.permissions(home, actor), op, dict(sub=sub))  # it may have been taken from this person meanwhile
    if kind == 'registers':
        with closing(e.db(home)) as c:
            emd.schema(c)
            unread = emd.unread(c)
        if unread:  # of files of an earlier version
            with coord_ops.holding(b, ['inputs'], 'Coupons of EMD files'):
                emd.read_coupons(home, (lambda label, fn: b._sharing.run(label, fn, long=True)) if b._sharing else save, say)
    with coord_ops.holding(b, ['values'] if kind in ('registers', 'others') else [coord.sub_scope(sub)], name):
        if kind == 'reissue':
            r = tickets.recalculate(home, sub, options['period'], None, actor, more, save, say)
            text = f"{r['matched']:,} of {r['checked']:,} open lines have an original ticket, {r['changed']:,} new"
        elif kind == 'next':
            with closing(pool.db(home)) as c:
                month = options['month'] or pool.next_month(c.execute('SELECT last FROM scope WHERE sub=?', (sub,)).fetchone()[0])
            say(f'Reading the files of {month}')
            tag = lambda: related.tag(home, sub, month, actor, more, say)
            r = b._sharing.run('Next month tagging', tag, long=True) if b._sharing else tag()
            text = f"{r['matched']:,} of {r['checked']:,} open lines are in the files of {month}{r['more']}"
        elif kind == 'registers':
            r = register_values.compute(home, dict(sub=sub, period=options['period'], new=options['new'], years=more), actor, None, save, say)
            text = f"{r['documents']:,} documents computed" if r['documents'] or not options['new'] else 'Every open document has values already'
        else:
            r = other_subs.compute(home, sub, actor, save, say, kept, more)
            text = f"{r['found']:,} of {r['documents']:,} documents are open in another subnominal"
    return text + '.' + (f" {r['note']}" if r.get('note') else '')


def _done(b, run, step, kept, say):
    """Do one step and note how it went. False: somebody else was first, and it is to be tried again."""
    step['state'], step['text'], began, side = RUNNING, '', time.perf_counter(), sides.now()
    try:
        sides.use('')  # a subnominal of either tab, whatever the page shows meanwhile
        step['text'] = _step(b, step['sub'], step['kind'], run.options, say, kept)
        state = DONE
    except related.NoFile as exc:
        step['text'], state = str(exc), NOFILE
    except coord.Later as exc:
        step['text'], state = str(exc), WAITING
    except ValueError as exc:
        step['text'], state = str(exc), FAILED
    except (Exception, stopping.Stopped) as exc:
        if stopping.asked():
            state = STOPPED
        else:
            logging.exception('Computation of %s failed: %s', step['sub'], step['kind'])
            step['text'], state = datastore.full(exc) or 'It could not be completed. See desktop.log.', FAILED
    finally:
        sides.use(side)
    step['seconds'] = round(time.perf_counter() - began, 1)
    step['state'] = state
    return state != WAITING


def work(b, run, busy):
    """The job of a run. busy(): whether another job of the window runs, so that its memory is left alone.

    A step that finds its subnominal in use goes to the end of the list, and is tried again there for up to PATIENCE seconds."""
    part = lambda: sum(s['state'] not in (WAITING, RUNNING) for s in run.steps) / len(run.steps)
    with tempfile.TemporaryDirectory(prefix='17029-compute-', ignore_cleanup_errors=True) as folder:
        kept, todo, until = dict(folder=folder), run.steps, None
        while todo and not run.stop:
            again = []
            for step in todo:
                if run.stop:
                    break
                at = f"{step['sub']}: {KINDS[step['kind']][0]}"
                say = lambda text='', at=at: b._say(dict(text=at + (f'. {text}' if text else ''), part=part()))
                say()
                if not _done(b, run, step, kept, say):
                    again.append(step)
                elif not busy():
                    datastore.give_back()  # what the next subnominal does not need
            if again and len(again) == len(todo):  # nothing else is left to do meanwhile
                until = until or time.monotonic() + PATIENCE
                if time.monotonic() >= until:
                    for step in again:
                        step['state'] = FAILED
                    break
                b._say(dict(text=f"{again[0]['sub']}: waits. {again[0]['text']}", part=part()))
                pause = time.monotonic() + PAUSE
                while time.monotonic() < pause and not run.stop:
                    time.sleep(.1)
            else:
                until = None
            todo = again
        for step in run.steps:
            if step['state'] == WAITING:
                step['state'] = STOPPED
    run.ended = time.time()
    r = run.view()
    stopped = sum(s['state'] == STOPPED for s in run.steps)
    told = [f"{r['done']} of {r['total']} done", r['nofile'] and f"{r['nofile']} without a file yet", r['failed'] and f"{r['failed']} not possible", stopped and f'{stopped} stopped']
    return dict(r, text=', '.join(filter(None, told)) + '.')


# ---- the operations ----------------------------------------------------------------------------------------

def show(b, q, perms, allowed):
    """compute-list: how things stand, and the last run of this window. q['only']='run': the run alone."""
    out = {} if q.get('only') == 'run' else listing(b._data, allowed, perms['off'])
    return dict(out, run=b._run.view() if b._run else None)


def start(b, q, perms, allowed):
    options = dict(month=e.period_key(q['month']) if str(q.get('month') or '').strip() else '', period=e.period_key(q['period']) if str(q.get('period') or '').strip() else '',
                   new='1' if q.get('new') == '1' else '', years=q.get('years') or '')
    run = Run(plan(b._data, q, perms, allowed), options, b._actor)

    def job():
        try:
            return work(b, run, b._others_busy)
        finally:
            run.ended = run.ended or time.time()
    job.saves_itself = True
    got = b._start(job)
    b._run = run
    return got


def stop(b, q, perms, allowed):
    if b._run and b._run.ended is None:
        b._run.stop = True
    return b._run.view() if b._run else None


OPS = {'compute-list': show, 'compute-start': start, 'compute-stop': stop}
