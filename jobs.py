"""What runs beside the screens: in which lane, what it is called, and what the bar at the top says about it.

A lane does one job at a time, and the lanes do not wait for each other:

    compute   the run of the screen Computations, which can take long (computations.py)
    heavy     what works on a whole month, a whole subnominal or many files
    light     searches, previews, exports and small saves, so that the other screens can be used meanwhile

Saves of different lanes come one after another in the databases, and each takes the locks of its subnominals as if it were alone. A few
jobs replace whole databases or folders: they run alone.
"""
import re
import time

import datastore
import stopping

COMPUTE = 'compute-start'
# op: what it is called. Its result can be shown after the screen was left: the bar says it is ready and leads back to it.
KEPT = {COMPUTE: 'Computations', 'generate': 'Generating exceptions', 'files-load': 'Loading files', 'upload': 'Loading a file', 'reco-generate': 'Reconciliation', 'reco-check': 'Checking the reconciliation', 'reco-steps-run': 'Reconciliation in steps', 'reco-steps-check': 'Checking the reconciliation in steps', 'reco-all-approve': 'Approving proposals',
        'reco-approve': 'Approving proposals', 'pool-release': 'Adding months to the pool', 'ar-clear': 'Clearing receivables', 'ar-ccd': 'Breaking up receivables', 'mi-read': 'Reading the manual invoice file', 'mi-take-all': 'Loading manual invoices', 'manual-take': 'Looking for manual items', 'notes-apply': 'Comments and notes',
        'split-apply': 'Splitting lines', 'tag-apply': 'Accounts on open lines', 'reopen-apply': 'Reopening offset cases', 'part-add': 'Opening lines', 'values-run': 'Computing registers',
        'entry-find': 'Looking for entries in OF', 'dated-save': "Saving today's report", 'workspace-backup': 'Backup', 'period-pack': 'Period files', 'export': 'Excel file of the drafts', 'run-issues': 'Excel file of the issues',
        'export-pool': 'Excel file of the pool', 'export-offsets': 'Excel file of the Offset Pool', 'report-export': 'Report', 'dashboard-export': 'Excel file of the dashboard', 'custom-export': 'Report',
        'release-publish': 'Publishing the new version', 'update-save': 'Saving the new version',
        'manual-suggest': 'Looking for matches', 'manual-suggest-take': 'Offsetting suggested matches', 'manual-suggest-export': 'Excel file of the suggested matches',
        'values-export': 'Excel file of the registers', 'register-export': 'Excel file of the register', 'lookup-export': 'Excel file of the lookup'}
HEAVY = frozenset(('reco-steps-run', 'reco-steps-check', 'prepared-clear', 'generate', 'files-load', 'upload', 'reco-generate', 'reco-check', 'reco-all-approve', 'pool-release', 'ar-clear', 'ar-ccd', 'mi-take-all', 'issue-take', 'notes-apply', 'split-apply', 'tag-apply', 'reopen-apply', 'part-add', 'values-run',
                   'ccd-diff-load', 'entry-find', 'emd-coupons', 'ticket-recalculate', 'next-tag', 'manual-suggest', 'manual-suggest-take', 'auto-remarks-save'))
ALONE = {'erase-apply': 'Deleting data of a subnominal', 'restore-apply': 'Restoring a backup', 'year-delete': 'Deleting a year', 'year-mend': 'Opening a year again', 'year-follow': 'Opening the current year',
         'storage-compact': 'Compacting the data', 'storage-clean': 'Cleaning up', 'archive-put': 'Archive', 'archive-back': 'Archive', 'settings-folder-save': 'Changing the data folder'}

# What the others are called, on the screen Jobs. A name that says what a person asked for.
NAMED = {'guide-save': 'User manual as PDF', 'line-origin-export': 'Excel file of a line', 'issue-take': 'Reconciling an issue group', 'issue-text': 'Comments of an issue group', 'actions-export': 'Excel file of the activity log', 'new-lines-add': 'New lines', 'new-lines-undo': 'Taking new lines back', 'mi-file': 'Opening the manual invoice file', 'mi-take': 'Lines of a manual invoice', 'issue-export': 'Excel file of issue groups', 'attach-add': 'Attaching files', 'attach-save': 'Saving an attached file', 'erase-look': 'Checking what can be deleted', 'sub-parts-save': 'Switches of a subnominal', '360-files': 'Document 360: files', '360-pdf': 'Document 360: PDF', '360-search': 'Document 360', 'annotation-save': 'Comment on a line', 'ar-split': 'Splitting a receivable', 'ar-suggest': 'Receivable: suggested documents',
         'archive-check': 'Archive: check', 'archive-list': 'Archive: list', 'ccd': 'CCD lookup', 'ccd-diff-export': 'Excel file of the CCD difference', 'ccd-diff-pick': 'Comparing a CCD file', 'custom-run': 'Report',
         'input-review-export': 'Excel file of the Input File Review', 'input-review-run': 'Input File Review', 'line-join': 'Joining a line', 'line-split': 'Splitting a line', 'lookup-file': 'Lookup: reading the file', 'lookup-run': 'Bulk lookup',
         'lookup-sheet': 'Lookup: reading the sheet', 'manual-load': 'Manual exceptions', 'manual-template': 'Template for manual exceptions', 'notes-check': 'Checking comments and notes', 'notes-file': 'Reading comments and notes', 'notes-template': 'Template for comments and notes',
         'open-check': 'Checks of the pool', 'open-check-export': 'Excel file of the checks', 'opening-amend': 'Changing an opening', 'opening-amend-preview': 'Reading an opening file', 'opening-amend-template': 'Opening file', 'opening-current': 'Opening file', 'opening-dashboard': 'Openings',
         'opening-preview': 'Reading an opening file', 'original-save': 'Saving an uploaded file', 'reco-check-export': 'Excel file of the reconciliation', 'reco-approve-check': 'Checking the approval', 'manual-check': 'Checking a manual reconciliation', 'auto-remarks-look': 'Checking final remarks', 'auto-remarks-save': 'Final remarks from the next month tag', 'share-look': 'Checking tags to share', 'share-save': 'Sharing tags', 'reconciled-export': 'Excel file of a reconciliation',
         'relation-preview': 'Related documents', 'reopen-check': 'Checking what to reopen', 'report-summary': 'Report', 'restore-pick': 'Reading a backup', 'short-export': 'Excel file of Short / Over', 'split-back': 'Undoing a split', 'split-check': 'Checking a split', 'split-file': 'Reading splits',
         'split-template': 'Template for splits', 'storage-status': 'Storage', 'month-lines-export': 'Excel file of the lines by month', 'ar-export': 'Excel file of what is pending', 'prepared-progress': 'Document 360: what is prepared', 'prepared-clear': 'Removing prepared answers', 'files-pick': 'Reading files', 'entry-export': 'Excel file of an entry', 'entry-list-export': 'Excel file of the entries', 'entry-preview': 'Preview of an entry', 'balance-file': 'OF balances', 'balance-paste': 'OF balances', 'balance-template': 'Template for OF balances'}
FIRM = frozenset((*ALONE, 'release-publish', 'update-save'))  # replace whole databases, folders or the app: they are not stopped half way


def lane(op):
    return 'compute' if op == COMPUTE else 'heavy' if op in HEAVY else 'light'


def called(op):
    import coord_ops
    return KEPT.get(op) or ALONE.get(op) or NAMED.get(op) or coord_ops.SUB.get(op) or (coord_ops.GLOBAL.get(op) or ('', ''))[1] or 'A job of this window'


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
    if op in ('reco-check', 'reco-steps-check'):
        return f"{r['done']['documents']:,} documents to offset, difference AED {r['done']['difference']}. Confirm it."
    if op == 'reco-steps-run':
        return f"{r.get('auto', 0):,} groups offset in steps."
    if op == 'reco-generate':
        return f"{r.get('auto', 0):,} groups offset, {r.get('proposed', 0):,} proposals wait for approval."
    if op == 'generate':
        return 'The drafts are ready.'
    if op == 'manual-take':
        return f"{r.get('waiting', 0):,} found."
    return 'Finished.'


class Ended(ValueError):
    """A job that was stopped by the person, in words."""


def run(token, fn, *args):
    """Do a job that can be stopped (stopping.py)."""
    with stopping.under(token):
        try:
            out = fn(*args)
        except BaseException as exc:
            if token.asked:
                raise Ended('Stopped. ' + ('What it had finished before is saved, nothing after it.' if token.saved else 'Nothing was saved.')) from exc
            raise
        if token.asked and not token.saved:  # nothing was saved, and what it says may leave something out
            raise Ended('Stopped. Nothing was saved.')
        return out


def ended(x, job):
    """How a finished job ended: done, stopped or failed, and what it says."""
    exc = job.exception()
    if exc is None:
        return 'stopped' if x['op'] == COMPUTE and x['token'].asked else 'done', told(x['op'], job.result())  # the computations say themselves how far they came
    return 'stopped' if isinstance(exc, Ended) else 'failed', str(exc) if isinstance(exc, ValueError) else datastore.full(exc) or 'It could not be completed. See desktop.log.'


def everything(facts, jobs, steps, past):
    """For the screen Jobs: the jobs of this window, those that run first, then the latest."""
    out = []
    for ident, x in facts.items():
        if jobs.get(ident) is None or jobs[ident].done():
            continue
        step, token = steps.get(ident, ''), x['token']
        out.append(dict(id=ident, op=x['op'], name=called(x['op']), page=x['page'], tab=x['tab'], at=x['at'], state='stopping' if token.asked else 'runs', step=step if isinstance(step, str) else step['text'],
                        part=part(step) if isinstance(step, str) else step['part'], stop=x['op'] not in FIRM, seconds=round(time.time() - x['at'], 1)))
    return dict(running=out[::-1], past=list(past)[::-1])


def listing(facts, jobs, steps):
    """What the bar shows: the jobs that run, and those that ended while nobody waited for them on their screen. Newest last."""
    out = []
    for ident, x in facts.items():
        job = jobs.get(ident)
        if job is None or job.done() and (x['seen'] or x['op'] not in KEPT):
            continue
        row = dict(id=ident, op=x['op'], lane=x['lane'], name=called(x['op']), page=x['page'], tab=x['tab'], kept=x['op'] in KEPT, at=x['at'], done=job.done(), failed=False, step='', part=None,
                   stop=not job.done() and x['op'] not in FIRM, stopping=x['token'].asked)
        if not job.done():
            step = steps.get(ident, '')
            row.update(step=step if isinstance(step, str) else step['text'], part=part(step) if isinstance(step, str) else step['part'])
        else:
            state, text = ended(x, job)
            row.update(step=text, **(dict(part=1) if state == 'done' else dict(failed=True)))
        out.append(row)
    return out
