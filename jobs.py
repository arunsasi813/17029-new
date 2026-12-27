"""What runs beside the screens: in which lane, what it is called, and what the bar at the top says about it.

A lane does one job at a time, and the lanes do not wait for each other:

    compute   the run of the screen Computations, which can take long (computations.py)
    heavy     what works on a whole month, a whole subnominal or many files
    light     searches, previews, exports and small saves, so that the other screens can be used meanwhile

Saves of different lanes come one after another in the databases, and each takes the locks of its subnominals as if it were alone. A few
jobs replace whole databases or folders: they run alone.
"""
import re

COMPUTE = 'compute-start'
# op: what it is called. Its result can be shown after the screen was left: the bar says it is ready and leads back to it.
KEPT = {COMPUTE: 'Computations', 'generate': 'Generating exceptions', 'files-load': 'Loading files', 'upload': 'Loading a file', 'reco-generate': 'Reconciliation', 'reco-check': 'Checking the reconciliation', 'reco-all-approve': 'Approving proposals',
        'reco-approve': 'Approving proposals', 'pool-release': 'Adding months to the pool', 'ar-clear': 'Clearing receivables', 'ar-ccd': 'Breaking up receivables', 'manual-take': 'Looking for manual items', 'notes-apply': 'Comments and notes',
        'split-apply': 'Splitting lines', 'tag-apply': 'Accounts on open lines', 'reopen-apply': 'Reopening offset cases', 'part-add': 'Opening lines', 'values-run': 'Computing registers',
        'entry-find': 'Looking for entries in OF', 'dated-save': "Saving today's report", 'workspace-backup': 'Backup', 'period-pack': 'Period files', 'export': 'Excel file of the drafts', 'run-issues': 'Excel file of the issues',
        'export-pool': 'Excel file of the pool', 'export-offsets': 'Excel file of the Offset Pool', 'report-export': 'Report', 'dashboard-export': 'Excel file of the dashboard', 'custom-export': 'Report',
        'release-publish': 'Publishing the new version', 'update-save': 'Saving the new version',
        'values-export': 'Excel file of the registers', 'register-export': 'Excel file of the register', 'lookup-export': 'Excel file of the lookup'}
HEAVY = frozenset(('generate', 'files-load', 'upload', 'reco-generate', 'reco-check', 'reco-all-approve', 'pool-release', 'ar-clear', 'ar-ccd', 'notes-apply', 'split-apply', 'tag-apply', 'reopen-apply', 'part-add', 'values-run',
                   'ccd-diff-load', 'entry-find', 'emd-coupons', 'ticket-recalculate', 'next-tag'))
ALONE = {'restore-apply': 'Restoring a backup', 'year-close': 'Closing the year', 'year-delete': 'Deleting a year', 'year-mend': 'Opening a year again', 'year-follow': 'Opening the current year',
         'storage-compact': 'Compacting the data', 'storage-clean': 'Cleaning up', 'archive-put': 'Archive', 'archive-back': 'Archive', 'settings-folder-save': 'Changing the data folder'}


def lane(op):
    return 'compute' if op == COMPUTE else 'heavy' if op in HEAVY else 'light'


def called(op):
    import coord_ops
    return KEPT.get(op) or ALONE.get(op) or coord_ops.SUB.get(op) or (coord_ops.GLOBAL.get(op) or ('', ''))[1] or 'A job of this window'


def room(op, running):
    """The lane a job goes to, or a refusal that says what has to end first. running: the facts of the jobs that are not finished."""
    mine = lane(op)
    for x in running:
        if x['op'] in ALONE:
            raise ValueError(f'{called(x["op"])} is running and has to finish first.')
        if op in ALONE:
            raise ValueError(f'{called(x["op"])} is still running. Start this when it has finished.')
        if x['lane'] == mine:
            raise ValueError(f'Another job is running: {called(x["op"])}. Start this when it has finished.')
    return mine


def part(text):
    """How far a job is, from 0 to 1, when what it says counts: 'Reading 3 of 12: OF.tsv'. None otherwise."""
    m = re.search(r'\b(\d[\d,]*) of (\d[\d,]*)\b', text or '')
    if not m:
        return None
    n, of = (int(x.replace(',', '')) for x in m.groups())
    return max(0, n - 1) / of if of and n <= of else None


def told(op, result):
    """The result of a job in a line, for the bar."""
    if isinstance(result, str):
        return f'Saved {result}.' if op.endswith(('export', '-pack', '-backup')) or op in ('export-pool', 'export-offsets') else result
    r = result if isinstance(result, dict) else {}
    if op == COMPUTE:
        return r.get('text', '')
    if op == 'files-load':
        return f"{r.get('loaded', 0)} loaded" + (f", {r['failed']} not loaded" if r.get('failed') else '') + '.'
    if op == 'reco-check':
        return f"{r['done']['documents']:,} documents to offset, difference AED {r['done']['difference']}. Confirm it."
    if op == 'reco-generate':
        return f"{r.get('auto', 0):,} groups offset, {r.get('proposed', 0):,} proposals wait for approval."
    if op == 'generate':
        return 'The drafts are ready.'
    if op == 'manual-take':
        return f"{r.get('waiting', 0):,} found."
    return 'Finished.'


def listing(facts, jobs, steps):
    """What the bar shows: the jobs that run, and those that ended while nobody waited for them on their screen. Newest last."""
    out = []
    for ident, x in facts.items():
        job = jobs.get(ident)
        if job is None or job.done() and (x['seen'] or x['op'] not in KEPT):
            continue
        row = dict(id=ident, op=x['op'], lane=x['lane'], name=called(x['op']), page=x['page'], tab=x['tab'], kept=x['op'] in KEPT, at=x['at'], done=job.done(), failed=False, step='', part=None)
        if not job.done():
            step = steps.get(ident, '')
            row.update(step=step if isinstance(step, str) else step['text'], part=part(step) if isinstance(step, str) else step['part'])
        elif job.exception():
            row.update(failed=True, step=str(job.exception()) if isinstance(job.exception(), ValueError) else 'It could not be completed. See desktop.log.')
        else:
            row.update(step=told(x['op'], job.result()), part=1)
        out.append(row)
    return out
