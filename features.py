"""What people may use: the features of the app, their parts, and what an administrator switched off.

Everything is allowed until it is unticked under Admin panel > Features. A part can be switched off

  for everyone   nobody can use it then, administrators included, whatever a group or a person is allowed;
  for a group    of staff;
  for a person   who otherwise has what the group has. A person can also be allowed what the group is not.

This comes on top of the access level of a group (workspace.py): a tick never gives more than the level does.
workspace.authorize() asks check() before every operation, so what is switched off is refused, wherever the
request comes from; the page hides it as well (ui.js, applyRights). Only what differs from "allowed" is
stored, in access_feature of the access database, so it is the same on every PC of a shared workspace.

Every operation of the bridge is named here once, in OPS or in ALWAYS (test_features.py checks that).
"""
import hashlib
import json
import sqlite3
from collections import OrderedDict

# (key, name, what it is, parts). A part: (key, name, the part whose screen it is on, or '').
FEATURES = (
    ('home', 'Overview', 'The first screen', (
        ('figures', 'Figures, charts, close status and what is waiting', ''),)),
    ('inputs', 'Input files', 'OF, SLP3209, CCD4009 and Exchange IT files of a month', (
        ('view', 'See the loaded files', ''),
        ('load', 'Load files', 'inputs.view'),
        ('remove', 'Take a file out, or choose the version in use', 'inputs.view'),
        ('original', 'Download the files as they were uploaded', 'inputs.view'),
        ('difference', 'CCD difference: load what changed in a newer file', 'inputs.view'),
        ('review', 'Input File Review', ''),
        ('checks', 'Input File Review: change and add comparisons', 'inputs.review'))),
    ('rates', 'Exchange rates', 'Monthly rates to AED', (
        ('view', 'See the rates', ''),
        ('load', 'Load rate files', 'rates.view'),
        ('correct', 'Correct the month of a file, or take it out', 'rates.view'),
        ('export', 'Export to Excel', 'rates.view'))),
    ('generate', 'Generate exceptions', 'From the files of a month to the Exception Pool', (
        ('draft', 'Generate drafts and export them', ''),
        ('manual', 'Upload the exceptions of a month from Excel', ''),
        ('balances', 'Load the OF balances the months are released with', ''),
        ('release', 'Release a month into the Exception Pool', ''))),
    ('pool', 'Exception Pool', 'The open lines of the released months', (
        ('view', 'See the open lines', ''),
        ('export', 'Download to Excel', 'pool.view'),
        ('notes', 'Comment, final remarks and notes of a line', 'pool.view'),
        ('bulk', 'Comments and notes for many lines from Excel', 'pool.view'),
        ('split', 'Split a line, or undo a split', 'pool.view'),
        ('splits', 'Split many lines from Excel', 'pool.split'),
        ('new', 'Add new lines that total zero', 'pool.view'),
        ('remarks', 'Comments from Excel: add a new final remark to the list', 'pool.bulk'),
        ('next', 'Next month tagging', 'pool.view'),
        ('auto', 'Final remarks from the next month tag: check and save them', 'pool.next'),
        ('share', 'Tags: share one with the other subnominals of a document, and see those they shared', 'pool.view'),
        ('reissue', 'Recalculate reissues', 'pool.view'),
        ('registers', 'Register values: see LG, RAF, Short / Over, Paid Seat, EMD', 'pool.view'),
        ('compute', 'Register values: compute them', 'pool.registers'),
        ('others', 'Other subnominals: see and compute what they have open for a document', 'pool.view'),
        ('inter', 'Check: tickets open in more than one subnominal', 'pool.view'),
        ('conjunction', 'Check: conjunction tickets', 'pool.view'),
        ('gap', 'Difference with OF: see it', 'pool.view'),
        ('post', 'Difference with OF: add or take back a line for it', 'pool.gap'))),
    ('reco', 'Reconciliation', 'Automatic matching and proposals', (
        ('document', 'Match by document number', ''),
        ('original', 'Match by original ticket', ''),
        ('conjunction', 'Match conjunction tickets', ''),
        ('approve', 'Approve proposals', ''),
        ('steps', 'Reconcile in steps', ''),
        ('order', 'In steps: change the order and the rules for oneself', 'reco.steps'),
        ('orders', 'In steps: set the order and the rules for everyone', 'reco.steps'))),
    ('manual', 'Manual Reco', 'Lines selected by hand', (
        ('match', 'Find, select and offset lines', ''),
        ('suggest', 'Suggested matches: look for them and offset many in one go', 'manual.match'),
        ('impact', 'Post the waiting differences as an Exchange Impact line', ''))),
    ('entries', 'Entries', 'What was reviewed goes to its account', (
        ('accounts', 'Say which account open lines go to', 'pool.view'),
        ('view', 'See the entries', ''),
        ('generate', 'Preview and generate an entry', 'entries.view'),
        ('reference', 'Enter OF references by hand', 'entries.view'),
        ('clear', 'Clear an entry against its posting', 'entries.view'),
        ('cancel', 'Cancel an entry', 'entries.view'),
        ('incoming', 'Allocation: see what entries of other subnominals transfer, and the lines kept for it', 'entries.view'),
        ('allocate', 'Allocation: choose the lines that are kept', 'entries.incoming'),
        ('options', 'Options of the entries: change them', 'entries.view'),
        ('export', 'Save entries to Excel', 'entries.view'))),
    ('issues', 'Issue groups', 'Lines and documents of one matter, followed together', (
        ('view', 'See the groups', ''),
        ('edit', 'Open and close groups, add and take out lines, comment', 'issues.view'),
        ('work', 'Lock the lines of a group, reconcile them within it, and comment on them together', 'issues.edit'),
        ('export', 'Save groups to Excel', 'issues.view'))),
    ('attach', 'Attachments', 'Files attached to issue groups, lines and documents', (
        ('view', 'See, open and save them', ''),
        ('add', 'Attach files, and take out your own', 'attach.view'))),
    ('log', 'Activity log', 'Who did what and when', (
        ('view', 'See and export the log', ''),)),
    ('offsets', 'Offset Pool', 'Completed reconciliations', (
        ('view', 'See reconciliations and their lines', ''),
        ('export', 'Download to Excel', 'offsets.view'),
        ('reopen', 'Reopen offset cases', 'offsets.view'))),
    ('ar', 'Receivables pending', 'Invoices that wait for their breakup', (
        ('view', 'See the invoices', ''),
        ('breakup', 'Clear them with a breakup workbook', 'ar.view'),
        ('split', 'Split one on the screen, whole or in part', 'ar.view'),
        ('ccd', 'Break them up from the CCD files', 'ar.view'),
        ('invoices', 'Break them up from the manual invoice file, and clean its lines', 'ar.view'))),
    *((key, name, note, (
        ('view', 'See and search the lines', ''),
        ('load', 'Load files', key + '.view'),
        ('correct', 'Correct the month of a file, or take it out', key + '.view'),
        ('export', 'Export to Excel', key + '.view')))
      for key, name, note in (('lg', 'LG Pool', 'Register of LG lines'), ('raf', 'RAF Pool', 'Register of RAF lines'), ('paid', 'Paid Seat', 'Register of paid seats'),
                              ('emd', 'EMD', 'Register of EMD numbers'), ('reissue', 'Reissue Pool', 'Register of reissued tickets'))),
    ('short', 'Short / Over', 'Snapshots of the collection accounts', (
        ('view', 'See and search the lines', ''),
        ('load', 'Load a snapshot', 'short.view'),
        ('export', 'Export to Excel', 'short.view'))),
    ('doc360', 'Document 360', 'Everything about one document', (
        ('search', 'Search a document', ''),
        ('files', 'Look inside the uploaded files', 'doc360.search'),
        ('archive', 'Look in the archive', 'doc360.search'),
        ('export', 'Save the PDF or Excel report', 'doc360.search'))),
    ('reports', 'Reports', 'Balances, ageing and reports of your own', (
        ('summary', 'Reconciliation summary', ''),
        ('remarks', 'Monthly by Final remarks', ''),
        ('ageing', 'Open-item ageing', ''),
        ('impact', 'Dashboard, Impact: the open balance by what probably clears it, and the possible P&L impact', 'pool.registers'),
        ('period', 'Period transactions and files', ''),
        ('dated', 'Saved as on a date: open and compare', ''),
        ('keep', "Saved as on a date: save today's report", 'reports.dated'),
        ('custom', 'Custom reports', ''),
        ('relations', 'Relationships', ''),
        ('export', 'Download reports to Excel', ''))),
    ('lookup', 'Bulk Lookup', 'A list of documents checked in one go', (
        ('run', 'Look up a list', ''),
        ('export', 'Save the result to Excel', 'lookup.run'))),
    ('setup', 'Setup', 'What the workspace is set up with', (
        ('opening', 'Opening & Subnominals', ''),
        ('parts', 'Upload the documents of an opening that was entered as one amount', 'setup.opening'),
        ('accounts', 'Accounts & final remarks', ''))),
    ('files', 'Downloads', 'Every Excel, PDF and ZIP file the app can save, on any screen', (
        ('save', 'Save files', ''),)),
)
NAMES = {f'{key}.{part}': f'{name}: {title}' for key, name, _, parts in FEATURES for part, title, _ in parts}
NEEDS = {f'{key}.{part}': need for key, _, _, parts in FEATURES for part, _, need in parts}
SCOPES = ('everyone', 'group', 'person')

# The feature that the files of a register or source belong to, by the name uploads.py and registers.py give it.
ROLES = {'LG': 'lg', 'RAF': 'raf', 'Paid Seat': 'paid', 'EMD': 'emd', 'Reissue': 'reissue', 'Exchange rates': 'rates', **dict.fromkeys(('OF', 'SLP', 'CCD', 'Exchange IT'), 'inputs')}
LOADS = '|'.join(dict.fromkeys(f'{k}.load' for k in ROLES.values()))
# Parts only administrators have, until they are given to everyone, a group or a person. Every other part is allowed until it is switched off.
GIVEN = ('reco.orders',)
MATCHES = ('reco.document', 'reco.original', 'reco.conjunction', 'reco.approve')
VIEWS = {'summary': 'reports.summary', 'remarks': 'reports.remarks', 'ageing': 'reports.ageing'}  # of the reconciliation report

# Data shown on more than one screen: the part that has to be on for it. For the sections of Document 360, the places it names for a
# search with *, the tables of Bulk Lookup and the models of custom reports. Several: every one of them.
SECTIONS = {**dict.fromkeys(('open', 'replaced', 'splits', 'notes'), 'pool.view'), **dict.fromkeys(('offset', 'reco', 'reopened'), 'offsets.view'), **dict.fromkeys(('accounts', 'transfers'), 'entries.view'),
            'lg': 'lg.view', 'raf': 'raf.view', 'paid': 'paid.view', 'emd': 'emd.view', 'reissue': 'reissue.view', 'short': 'short.view'}
PLACES = {'Exception Pool': 'pool.view', 'Earlier lines': 'pool.view', 'Offset Pool': 'offsets.view', 'LG Pool': 'lg.view', 'RAF Pool': 'raf.view', 'Paid Seat': 'paid.view', 'EMD register': 'emd.view',
          'Reissue Pool': 'reissue.view', 'Short / Over': 'short.view'}
TABLES = {'exception': ('pool.view',), 'opening_lines': ('pool.view',), 'all_items': ('pool.view', 'offsets.view'), **dict.fromkeys(('offset', 'offset_groups', 'reversals', 'reversal_members'), ('offsets.view',)),
          **dict.fromkeys(('entries', 'transfers'), ('entries.view',)), 'lg': ('lg.view',), 'raf': ('raf.view',), 'reissue': ('reissue.view',), **dict.fromkeys(('paid', 'paid_files'), ('paid.view',)),
          'short_over': ('short.view',), 'emd': ('emd.view',), 'rates': ('rates.view',), **dict.fromkeys(('ccd', 'input'), ('inputs.view',)), 'opening_log': ('setup.opening',), 'scope': (), 'release': ()}

# The parts a screen is for: it is offered while one of them is on. The other screens are for everybody, or for administrators.
PAGES = {'dash': 'home.figures', 'log': 'log.view', 'todo': 'home.figures', 'inputs': 'inputs.view', 'ccd-diff': 'inputs.difference', 'input-review': 'inputs.review', 'rates': 'rates.view', 'append': 'generate.draft|generate.manual|generate.release', 'balances': 'generate.balances',
         'pool': 'pool.view', 'pool-tags': 'entries.accounts', 'pool-gap': 'pool.gap', 'compute': 'pool.next|pool.reissue|pool.compute|pool.others', 'pool-split': 'pool.split', 'pool-new': 'pool.new', 'pool-notes': 'pool.notes|pool.bulk',
         'pool-checks': 'pool.inter|pool.conjunction', 'pool-registers': 'pool.registers', 'pool-share': 'pool.share', 'reco': '|'.join((*MATCHES, 'reco.steps')), 'manual': 'manual.match|manual.impact', 'entries': 'entries.view', 'issues': 'issues.view', 'offsets': 'offsets.view',
         'ar': 'ar.view', 'lg': 'lg.view', 'raf': 'raf.view', 'paid': 'paid.view', 'emd': 'emd.view', 'tickets': 'reissue.view', 'short': 'short.view', 'doc360': 'doc360.search',
         'reports': '|'.join(k for k in NAMES if k.startswith('reports.') and k != 'reports.export'), 'lookup': 'lookup.run', 'admin': 'setup.opening', 'accounts': 'setup.accounts'}


# ---- which parts an operation belongs to --------------------------------------------------------------------

def _json(text, empty):
    try:
        value = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        value = None
    return value if isinstance(value, type(empty)) else empty


def _role(part):
    """The part of the register the request names."""
    return lambda q: [f'{ROLES[q["role"]]}.{part}'] if q.get('role') in ROLES else []


def _picked(q):
    return [LOADS] if q.get('role') == 'Any' else _role('load')(q)


def _loaded(q):
    """Files of any kind can be loaded together: each needs the part of its own register."""
    roles = [x.get('role') for x in _json(q.get('items'), []) if isinstance(x, dict)] if q.get('role') == 'Any' else [q.get('role')]
    return sorted({f'{ROLES[r]}.load' for r in roles if r in ROLES}) or [LOADS]


def _basis(q):
    return ['reco.' + (q.get('basis') or 'document')] if (q.get('basis') or 'document') in ('document', 'original', 'conjunction') else []


def _checked(q):
    return ['pool.' + q['kind']] if q.get('kind') in ('inter', 'conjunction') else []


def _report(q):
    if q.get('kind') == 'template':
        return ['pool.bulk']
    return ['reports.export', *([VIEWS[q['view']]] if q.get('view') in VIEWS else VIEWS.values())]


def _computes(q):
    """Each computation that is asked for."""
    import computations
    asked = [k for k in str(q.get('kinds') or '').split(',') if k in computations.KINDS]
    return [computations.KINDS[k][1] for k in asked] or ['pool.next|pool.reissue|pool.compute|pool.others']


def _table(key):
    return list(TABLES.get(key, ()))


def _lookup(q):
    return ['lookup.run', *_table(_json(q.get('definition'), {}).get('table'))]


def _custom(q):
    import report_builder as rb
    d = _json(q.get('definition'), {})
    link = rb.REL.get(d.get('relationship') or '')
    return ['reports.custom', *_table(d.get('model')), *(_table(link[1]) if link else [])]


def _document(q):
    return ['doc360.search', *(['doc360.files'] if q.get('files') == '1' else []), *(['doc360.archive'] if q.get('archives') == '1' else [])]


# What an operation needs: parts that must all be on; with | between them, one of them is enough. A function works it out from the request.
OPS = {
    # input files, exchange rates and the registers
    'dashboard': ['home.figures'], 'dashboard-comments': ['home.figures'], 'overview-documents': ['home.figures', 'pool.view'], 'dashboard-items': ['home.figures', 'pool.view'], 'dashboard-export': ['home.figures', 'files.save'], 'files': ['inputs.view'], 'input-versions': ['inputs.view'], 'files-board': ['inputs.view'], 'originals': ['inputs.original'], 'original-save': ['inputs.original', 'files.save'], 'files-who': ['inputs.load'], 'ccd': ['inputs.view'], 'upload': ['inputs.load'], 'activate': ['inputs.remove'], 'source-remove': ['inputs.remove'],
    'files-pick': _picked, 'files-load': _loaded, 'register-files': _role('view'), 'register-month': _role('correct'), 'register-remove': _role('correct'), 'register-export': _role('export'),
    'ccd-diff-list': ['inputs.difference'], 'ccd-diff-pick': ['inputs.difference'], 'ccd-diff-load': ['inputs.difference'], 'ccd-diff-export': ['inputs.difference'],
    **dict.fromkeys(('input-review-files', 'input-review-setup', 'input-review-check', 'input-review-values', 'input-review-changes', 'input-review-run', 'input-review-detail', 'input-review-export'), ['inputs.review']),
    'input-review-save': ['inputs.checks'], 'input-review-change': ['inputs.checks'],
    'rates-search': ['rates.view'], 'ref-codes': _role('view'), 'ref-search': _role('view'), 'ref-configure': _role('view'), 'paid-search': ['paid.view'], 'emd-search': ['emd.view'], 'ticket-search': ['reissue.view'],
    'short-list': ['short.view'], 'short-export': ['short.export'], 'short-preview': ['short.load'], 'short-commit': ['short.load'], 'short-configure': ['short.view'],
    # a month
    'generate': ['generate.draft'], 'export': ['generate.draft|generate.manual'], 'run-issues': ['generate.draft|generate.manual'], 'release-options': ['generate.release'], 'pool-release': ['generate.release'],
    **dict.fromkeys(('balance-list', 'balance-template', 'balance-file', 'balance-paste', 'balance-save'), ['generate.balances']),
    'manual-template': ['generate.manual'], 'manual-load': ['generate.manual'], 'manual-add': ['generate.manual'],
    # the open pool
    'pool-list': ['pool.view'], 'export-pool': ['pool.export'], **dict.fromkeys(('pool-layout-list', 'pool-layout-save', 'pool-layout-use', 'pool-layout-remove'), ['pool.view']), 'annotation-read': ['pool.notes'], 'annotation-save': ['pool.notes'],
    'notes-template': ['pool.bulk'], 'notes-file': ['pool.bulk'], 'notes-paste': ['pool.bulk'], 'notes-check': ['pool.bulk'], 'notes-apply': ['pool.bulk'], 'notes-remarks': ['pool.remarks'],
    'auto-remarks-look': ['pool.auto'], 'auto-remarks-save': ['pool.auto'], **dict.fromkeys(('share-look', 'share-save', 'share-back', 'share-list', 'share-seen'), ['pool.share']),
    **dict.fromkeys(('split-template', 'split-file', 'split-paste', 'split-check', 'split-apply', 'split-back'), ['pool.splits']),
    **dict.fromkeys(('new-lines', 'new-lines-add', 'new-lines-undo'), ['pool.new']),
    'split-read': ['pool.split'], 'split-list': ['pool.split'], 'line-split': ['pool.split'], 'line-join': ['pool.split|ar.split'], **dict.fromkeys(('ar-read', 'ar-suggest', 'ar-split'), ['ar.split']), 'next-tag': ['pool.next'], 'ticket-recalculate': ['pool.reissue'],
    **dict.fromkeys(('values-options', 'values-summary', 'values-list', 'values-export', 'values-page'), ['pool.registers']), 'values-run': ['pool.compute'], 'emd-coupons': ['pool.compute'],
    **dict.fromkeys(('compute-list', 'compute-stop'), ['pool.next|pool.reissue|pool.compute|pool.others']), 'compute-start': _computes,
    'open-check': _checked, 'open-check-export': ['pool.inter|pool.conjunction'], 'gap-list': ['pool.gap'], 'gap-read': ['pool.gap'], 'gap-post': ['pool.post'], 'gap-back': ['pool.post'],
    # matching
    'reco-steps': ['reco.steps'], 'reco-steps-check': ['reco.steps'], 'reco-steps-run': ['reco.steps'], 'reco-steps-save': lambda q: ['reco.orders' if q.get('for') == 'all' else 'reco.order'],
    'reco-generate': _basis, 'reco-check': _basis, 'reco-ready': ['|'.join((*MATCHES, 'reco.steps'))], 'reco-check-export': ['|'.join((*MATCHES, 'reco.steps')) + '|manual.match'], 'reco-approve-check': ['reco.approve'], 'manual-check': ['manual.match'], 'reco-detail': ['|'.join(MATCHES)], 'reco-proposals': ['|'.join(MATCHES)], 'reco-approve': ['reco.approve'], 'reco-all-preview': ['reco.approve'], 'reco-all-approve': ['reco.approve'],
    **dict.fromkeys(('manual-suggest', 'manual-suggest-page', 'manual-suggest-lines', 'manual-suggest-take', 'manual-suggest-export'), ['manual.suggest']),
    'manual-search': ['manual.match'], 'manual-preview': ['manual.match'], 'manual-commit': ['manual.match'], 'manual-impact-list': ['manual.impact'], 'manual-impact-post': ['manual.impact'],
    # accounts and entries
    **dict.fromkeys(('tag-template', 'tag-file', 'tag-paste', 'tag-check', 'tag-apply', 'tag-give', 'tag-count', 'tag-read', 'tag-summary'), ['entries.accounts']),
    'entry-list': ['entries.view'], 'entry-detail': ['entries.view'], 'entry-todo': ['entries.view'], 'entry-preview': ['entries.generate'], 'entry-generate': ['entries.generate'], 'entry-ref': ['entries.reference'], 'entry-find': ['entries.view'],
    'entry-clear': ['entries.clear'], 'entry-cancel': ['entries.cancel'], 'entry-incoming': ['entries.incoming'], 'entry-incoming-detail': ['entries.incoming'], 'entry-seen': ['entries.incoming'], 'entry-allocations': ['entries.incoming'], 'entry-allocation': ['entries.incoming'], 'entry-options': ['entries.view'], 'entry-option-save': ['entries.options'],
    **dict.fromkeys(('entry-allocate', 'entry-allocation-free', 'entry-allocation-none', 'entry-allocation-clear'), ['entries.allocate']),
    'entry-export': ['entries.export'], 'entry-list-export': ['entries.export'],
    # issue groups and attachments
    **dict.fromkeys(('issue-list', 'issue-names', 'issue-read'), ['issues.view']), 'issue-about': ['issues.view|attach.view'], 'issue-export': ['issues.export'],
    **dict.fromkeys(('issue-save', 'issue-state', 'issue-say', 'issue-unsay', 'issue-add', 'issue-drop'), ['issues.edit']), **dict.fromkeys(('issue-lock', 'issue-sets', 'issue-take', 'issue-text'), ['issues.work']),
    **dict.fromkeys(('attach-list', 'attach-open', 'attach-save'), ['attach.view']), **dict.fromkeys(('attach-add', 'attach-paste', 'attach-remove'), ['attach.add']),
    'actions': ['log.view'], 'actions-export': ['log.view'], 'action-case': ['log.view|offsets.view'], 'action-line': ['log.view|pool.view'], 'line-origin': ['doc360.search'], 'line-origin-export': ['doc360.export'],
    # offset lines and receivables
    'reco-offsets': ['offsets.view'], 'reconciled-detail': ['offsets.view'], 'reconciled-export': ['offsets.export'], 'export-offsets': ['offsets.export'], 'reopen-check': ['offsets.reopen'], 'reopen-apply': ['offsets.reopen'],
    **dict.fromkeys(('mi-file', 'mi-read', 'mi-list', 'mi-invoice', 'mi-words', 'mi-word-save', 'mi-take', 'mi-take-all', 'mi-kept', 'mi-kept-lines', 'mi-forget'), ['ar.invoices']),
    'ar-pending': ['ar.view'], 'ar-export': ['ar.view'], 'ar-clear': ['ar.breakup'], 'ar-ccd': ['ar.ccd'], 'manual-take': ['ar.breakup'],
    # looking things up
    '360-search': _document, 'prepared-state': ['doc360.search'], 'prepared-progress': ['doc360.search'], '360-files': ['doc360.files'], '360-export': ['doc360.export'], '360-pdf': ['doc360.export'],
    'lookup-catalog': ['lookup.run'], 'lookup-file': ['lookup.run'], 'lookup-paste': ['lookup.run'], 'lookup-sheet': ['lookup.run'], 'lookup-list': ['lookup.run'], 'lookup-save': ['lookup.run'], 'lookup-delete': ['lookup.run'],
    'lookup-run': _lookup, 'lookup-export': lambda q: [*_lookup(q), 'lookup.export'],
    'report-summary': ['|'.join(VIEWS.values())], 'report-export': _report, 'period-transactions': ['reports.period'], 'month-lines': ['reports.period'], 'month-lines-export': ['reports.period', 'reports.export'], 'period-export': ['reports.period', 'reports.export'], 'period-pack': ['reports.period', 'reports.export'],
    'dated-list': ['reports.dated'], 'dated-read': ['reports.dated'], 'dated-compare': ['reports.dated'], 'dated-changes': ['reports.dated'], 'dated-export': ['reports.dated', 'reports.export'],
    'dated-changes-export': ['reports.dated', 'reports.export'], 'dated-save': ['reports.keep'], 'dated-remove': ['reports.dated'],
    'custom-catalog': ['reports.custom|reports.relations'], 'custom-list': ['reports.custom'], 'custom-save': ['reports.custom'], 'custom-run': _custom, 'custom-export': lambda q: [*_custom(q), 'reports.export'],
    'relation-preview': ['reports.relations'], 'relation-save': ['reports.relations'],
    # setup
    'opening-dashboard': ['setup.opening'], 'opening-status': ['setup.opening'], 'sub-overview': ['setup.opening'], 'sub-movement': ['setup.opening'], 'accounts-read': ['setup.accounts'],
    **dict.fromkeys(('opening-amend-template', 'opening-amend-preview', 'opening-amend', 'opening-delete', 'opening-current', 'opening-template', 'opening-preview', 'pool-opening', 'subnominal-save', 'side-save', 'opening-total', 'sub-parts-save', 'erase-look', 'erase-history', 'erase-apply'), ['setup.opening']),
    **dict.fromkeys(('part-list', 'part-template', 'part-file', 'part-add', 'part-back'), ['setup.parts']),
    **dict.fromkeys(('account-save', 'account-remove', 'remark-save', 'remark-add', 'remark-remove', 'sub-add', 'sub-remove', 'sub-from-of', 'layout-save', 'review-save', 'switch-save', 'switch-list'), ['setup.accounts']),
}
# The app itself, lists that several screens need, a person's own settings, and what only administrators have.
ALWAYS = set('guide-read guide-picture guide-save limit-ask limit-steps limit-steps-save limit-cases limit-lines limit-withdraw limit-decide look look-save report-logo report-logo-pick report-logo-save reco-due closing-day closing-day-save prepared-switch prepared-clear update-start update-state update-save service-seen service-detail maintenance-save maintenance-extend maintenance-say maintenance-end maintenance-through release-pick release-own release-publish release-withdraw open-tab sub-parts year-list year-lost year-open year-periods year-follow year-delete year-mend side-list settings-status appearance save-appearance preferences save-preferences job jobs-now jobs-all job-stop names name-save subnominals accounts-lists overview archive-months manual-tolerance gap-limit '
             'coord-status coord-leave coord-request coord-reply coord-force coord-data-share coord-data-copy coord-shared-test coord-shared-save coord-shared-clear '
             'settings-users settings-group-save settings-group-remove settings-user-save settings-user-remove settings-staff-add settings-folder-pick settings-folder-save settings-folder-open settings-history '
             'feature-list feature-save archive-list archive-check archive-put archive-back manual-tolerance-save gap-limit-save workspace-backup storage-status storage-compact storage-clean originals-clear restore-pick restore-apply'.split())
# These save a file: files.save has to be on as well.
SAVES = {op for op in OPS if op.endswith(('-export', '-template', '-pdf', '-pack')) or op in ('export', 'run-issues', 'export-pool', 'export-offsets', 'opening-current')}


def wanted(op, q):
    """What an operation needs: every item of the list; an item with | is one of several parts."""
    found = OPS.get(op, [])
    return [*(found(q) if callable(found) else found), *(['files.save'] if op in SAVES else [])]


# ---- what is off for a person ---------------------------------------------------------------------------------

TABLE = ('CREATE TABLE IF NOT EXISTS access_feature(scope TEXT NOT NULL,name TEXT NOT NULL COLLATE NOCASE,part TEXT NOT NULL,allowed INTEGER NOT NULL,PRIMARY KEY(scope,name,part)) WITHOUT ROWID')


def rules(c):
    """{(scope, name, part): allowed}: what differs from "allowed"."""
    try:
        return {(r[0], r[1].casefold(), r[2]): bool(r[3]) for r in c.execute('SELECT scope,name,part,allowed FROM access_feature')}
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):  # not prepared by this version yet
            return {}
        raise


def switched_off(found, group='', person='', admin=False):
    """{part: for whom it is off} for a member of a group, from rules(). A part goes with the screen it is on. 'given': nobody gave it, see GIVEN."""
    out, group, person = {}, group.casefold(), person.casefold()
    for part in NAMES:
        own = found.get(('person', person, part))
        if part in GIVEN:
            if own is False or own is None and not (admin or found.get(('group', group, part)) or found.get(('everyone', '', part))):
                out[part] = 'person' if own is False else 'given'
            continue
        if found.get(('everyone', '', part)) is False:
            out[part] = 'everyone'
        elif own is False:
            out[part] = 'person'
        elif own is None and found.get(('group', group, part)) is False:
            out[part] = 'group'
    more = True
    while more:
        more = {part: out[need] for part, need in NEEDS.items() if part not in out and need in out}
        out.update(more)
    return out


def pages_off(off):
    return [page for page, parts in PAGES.items() if all(part in off for part in parts.split('|'))]


def on(off, parts):
    """Whether every one of these parts is on."""
    return not any(part in off for part in ([parts] if isinstance(parts, str) else parts))


def orders(p):
    """Whether a person can change their own order of the reconciliation in steps, and the one for everyone."""
    return tuple(p['level'] != 'viewer' and on(p.get('off', {}), part) for part in ('reco.order', 'reco.orders'))


def refusal(p, part):
    if p['off'][part] == 'given':
        return f'{NAMES[part]}: this is for administrators, until one of them gives it to you under Admin panel > Features.'
    whom = {'everyone': 'everyone', 'group': f'the group {p.get("name", "")}', 'person': 'your account'}[p['off'][part]]
    return f'{NAMES[part]} is switched off for {whom}. An administrator can allow it under Admin panel > Features.'


def check(p, op, q):
    """Refuse an operation that belongs to a part that is off. p: what workspace.permissions() gives."""
    off = p.get('off')
    for wish in wanted(op, q) if off else ():
        ways = wish.split('|')
        if not any(part not in off for part in ways):
            raise ValueError(refusal(p, ways[0]))


# ---- the screen of the administrator ---------------------------------------------------------------------------

def level_of(part):
    """(what a group needs to use a part: read, write, upload, release or admin; whether a viewer can at least look at it)."""
    import workspace as w
    steps, found = ('write', 'upload', 'release'), set()
    for op, of in OPS.items():
        if part in (_all_parts(op) if callable(of) else {x for wish in of for x in wish.split('|')}):
            found.add('read' if op in w.READ else 'admin' if op in w.ADMIN else 'release' if op == 'pool-release' else 'upload' if op in w.UPLOADS else 'write')
    return next((x for x in steps if x in found), 'read' if 'read' in found or not found else 'admin'), 'read' in found or not found


def _all_parts(op):
    """Every part an operation can belong to, whatever is asked for."""
    if op.startswith('register-') or op.startswith('ref-'):
        return {f'{r}.{x}' for r in ROLES.values() for x in (['view'] if op in ('register-files', 'ref-codes', 'ref-search', 'ref-configure') else ['export'] if op == 'register-export' else ['correct'])} & set(NAMES)
    if op.startswith('files-'):
        return set(LOADS.split('|'))
    return {'reco-steps-save': {'reco.order', 'reco.orders'}, 'reco-generate': set(MATCHES[:3]), 'reco-check': set(MATCHES[:3]), 'open-check': {'pool.inter', 'pool.conjunction'}, 'report-export': {'pool.bulk', 'reports.export', *VIEWS.values()}, '360-search': {'doc360.search', 'doc360.files', 'doc360.archive'},
            'compute-start': {'pool.next', 'pool.reissue', 'pool.compute', 'pool.others'},
            'lookup-run': {'lookup.run'}, 'lookup-export': {'lookup.run', 'lookup.export'}, 'custom-run': {'reports.custom'}, 'custom-export': {'reports.custom', 'reports.export'}}[op]


def token(p):
    """A text that changes when what a person may do changes: the page of that person then looks again."""
    return hashlib.sha256(json.dumps([p['level'], p.get('name'), p['subs'], p['release'], p['upload'], sorted(p.get('off', {}).items())]).encode()).hexdigest()[:16]


def catalog():
    """The features as the screen shows them."""
    def shown(part, title, need):
        level, look = level_of(part)
        return dict(key=part, name=title, needs=need, level=level, look=look, given=part in GIVEN)
    return [dict(key=key, name=name, note=note, parts=[shown(f'{key}.{part}', title, need) for part, title, need in parts]) for key, name, note, parts in FEATURES]


def listing(c):
    """What is switched off or allowed, by scope and name: {'everyone': {part: allowed}, 'group': {name: {…}}, 'person': {account: {…}}}."""
    out = {'everyone': {}, 'group': {}, 'person': {}}
    for r in c.execute('SELECT scope,name,part,allowed FROM access_feature ORDER BY scope,name'):
        if r['part'] in NAMES:
            (out['everyone'] if r['scope'] == 'everyone' else out[r['scope']].setdefault(r['name'], {}))[r['part']] = bool(r['allowed'])
    return out


def change(c, scope, name, changes):
    """Within a save: set parts for everyone, a group or a person. changes: {part: True, False, or None for a person to have what the group has}.
    Returns {part: (before, after)} of those that changed."""
    if scope not in SCOPES or not isinstance(changes, dict) or not changes or any(part not in NAMES or value not in (True, False, None) for part, value in changes.items()):
        raise ValueError('Choose listed features.')
    name = '' if scope == 'everyone' else name
    done = OrderedDict()
    for part, value in changes.items():
        if value is None and scope != 'person':
            raise ValueError('Only a person can have what the group has.')
        row = c.execute('SELECT allowed FROM access_feature WHERE scope=? AND name=? AND part=?', (scope, name, part)).fetchone()
        before, after = bool(row[0]) if row else None, None if scope != 'person' and value is not (part in GIVEN) else value  # for a group only what differs is stored
        if before is after:
            continue
        if after is None:
            c.execute('DELETE FROM access_feature WHERE scope=? AND name=? AND part=?', (scope, name, part))
        else:
            c.execute('INSERT INTO access_feature VALUES(?,?,?,?) ON CONFLICT(scope,name,part) DO UPDATE SET allowed=excluded.allowed', (scope, name, part, int(after)))
        done[part] = (before, after)
    return done


def forget(c, scope, name):
    """Within a save: a group or a person is gone, and with it what was set for them."""
    c.execute('DELETE FROM access_feature WHERE scope=? AND name=?', (scope, name))


# ---- results that show data of several features ------------------------------------------------------------------

def trim_overview(r, off):
    """The figures of the Overview without those of features that are off: None stands for what is not shown."""
    if not off:
        return r
    gone = set() if on(off, 'entries.view') and on(off, 'entries.incoming') else {'new', 'new_rows'} if on(off, 'entries.view') else r['todo'].keys() - {'gaps', 'limits'}
    todo = {k: type(v)() if k in gone - {'tags'} or k == 'tags' and not on(off, 'pool.share') else v for k, v in r['todo'].items()}  # an empty list, or none
    out = dict(r, todo=dict(todo, gaps=todo['gaps'] if on(off, 'pool.gap') else []), registers={k: v for k, v in r['registers'].items() if on(off, dict(ROLES, **{'Short / Over': 'short'})[k] + '.view')})
    if not on(off, 'pool.view'):
        out.update(open=None, ageing=[], close=[], by_sub={}, amounts=dict(out['amounts'], open=None))
    if not on(off, 'pool.gap'):
        out['close'] = [dict(x, gap=None) for x in out['close']]
    for key, parts in (('pending', 'ar.view'), ('waiting', 'manual.impact')):
        if not on(off, parts):
            out[key] = None
            if key == 'pending':
                out['amounts'] = dict(out['amounts'], ar=None, manual=None)
            else:
                out['post'] = None
    if all(x in off for x in MATCHES):
        out['proposals'] = None
    if not on(off, 'inputs.view'):
        out['inputs'] = {}
    if not on(off, 'rates.view'):
        out['rates'] = None
    return out


def trim_report(r, off):
    """The summary report without the parts that are off."""
    keys = {'summary': 'summary', 'ageing': 'ageing', 'monthly': 'remarks'}
    return dict(r, **{k: [] for k, view in keys.items() if VIEWS[view] in off}) if off else r


def trim_tables(tables, off):
    """Tables of Bulk Lookup, or models of custom reports, that hold data of features that are on."""
    return {k: v for k, v in tables.items() if on(off, TABLES.get(k, ()))}
