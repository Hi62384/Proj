"""Derive disclosure-ready management signals from private account records."""
from datetime import date, datetime, timezone

from .content_history import METRICS


FIELDS = {
    'youtube_statistics': {'subscribers': int, 'views': int, 'videos': int, 'checked_unix': int},
    'tiktok_statistics': {'followers': int, 'likes': int, 'videos': int, 'checked_unix': int},
    'profile': {'title': str, 'purpose': str, 'status': str, 'platforms': list},
    'notes': {'items': list},
    'completed_work': {'items': list},
    'open_work': {'items': list, 'omitted': int},
    'subfranchises': {'items': list, 'omitted': int},
    'history': {'completed_projects': int},
    'commitments': {'unreviewed_messages': int, 'open_private_projects': int,
                    'overdue_private_projects': int, 'assignments_without_project': int},
    'content': {'platforms': int, 'publications': int, 'platforms_with_measurements': int,
                'platforms_with_active_monetization': int, 'measured_metrics': tuple(METRICS),
                'publications_with_comparable_metrics': int, 'publications_with_metric_growth': int},
    'finances': {'earned_income_recorded': bool, 'received_payment_recorded': bool,
                 'outstanding_invoices_recorded': bool,
                 'operating_contribution': ('unmeasured', 'positive', 'negative', 'mixed', 'break even')},
}


def checked_evidence(value):
    """Reject arbitrary account data at the hosted research boundary."""
    if not isinstance(value, dict) or set(value) - FIELDS.keys():
        raise ValueError('Choose supported account evidence from the review dialog.')
    checked = {}
    for section, entries in value.items():
        schema = FIELDS[section]
        if not isinstance(entries, dict) or entries.keys() != schema.keys():
            raise ValueError('The account evidence is incomplete.')
        for key, rule in schema.items():
            item = entries[key]
            if section == 'profile':
                from .accounts import ACCOUNT_STATUSES, normalize_platform_tags
                from .runner import SENSITIVE_TEXT
                if key == 'platforms':
                    try:
                        valid = (isinstance(item, list) and normalize_platform_tags(item) == item
                                 and all(not SENSITIVE_TEXT.search(tag) for tag in item))
                    except ValueError:
                        valid = False
                elif key == 'status':
                    valid = isinstance(item, str) and item in ACCOUNT_STATUSES
                else:
                    limit = 180 if key == 'title' else 10_000
                    valid = (isinstance(item, str) and len(item) <= limit
                             and (key != 'title' or bool(item.strip()))
                             and not SENSITIVE_TEXT.search(item))
            elif rule is bool:
                valid = type(item) is bool
            elif section.endswith('_statistics'):
                valid = type(item) is int and 0 <= item < 10**20
            elif rule is int:
                valid = type(item) is int and 0 <= item <= 10_000_000
            elif section == 'notes' and key == 'items':
                from .account_notes import CATEGORIES
                from .runner import SENSITIVE_TEXT
                valid = (isinstance(item, list) and len(item) <= 5 and all(
                    isinstance(note, dict) and set(note) == {'category', 'text'}
                    and note['category'] in CATEGORIES and isinstance(note['text'], str)
                    and 0 < len(note['text']) <= 600 and not SENSITIVE_TEXT.search(note['text'])
                    for note in item))
            elif section == 'completed_work' and key == 'items':
                from .runner import SENSITIVE_TEXT
                valid = (isinstance(item, list) and len(item) <= 5 and all(
                    isinstance(project, dict) and set(project) == {'id', 'title', 'description'}
                    and all(isinstance(project[field], str) and 0 < len(project[field]) <= limit
                            and not SENSITIVE_TEXT.search(project[field])
                            for field, limit in (('id', 80), ('title', 180), ('description', 600)))
                    for project in item))
            elif section == 'open_work' and key == 'items':
                from .private_projects import STATES
                from .runner import SENSITIVE_TEXT
                def valid_due(value):
                    if value == '':
                        return True
                    try:
                        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
                    except ValueError:
                        return False
                valid = (isinstance(item, list) and len(item) <= 20 and all(
                    isinstance(project, dict) and set(project) == {'title', 'state', 'due'}
                    and isinstance(project['title'], str) and 0 < len(project['title']) <= 180
                    and not SENSITIVE_TEXT.search(project['title'])
                    and isinstance(project['state'], str) and project['state'] in STATES and project['state'] != 'complete'
                    and valid_due(project['due']) for project in item))
            elif section == 'subfranchises' and key == 'items':
                from .accounts import ACCOUNT_STATUSES
                from .runner import SENSITIVE_TEXT
                valid = (isinstance(item, list) and len(item) <= 20 and all(
                    isinstance(entry, dict) and set(entry) == {'title', 'status'}
                    and isinstance(entry['title'], str) and 0 < len(entry['title']) <= 180
                    and not SENSITIVE_TEXT.search(entry['title']) and entry['status'] in ACCOUNT_STATUSES
                    for entry in item))
            elif key == 'measured_metrics':
                valid = (isinstance(item, list) and len(item) <= len(rule)
                         and all(isinstance(metric, str) and metric in rule for metric in item))
            else:
                valid = isinstance(item, str) and item in rule
            if not valid:
                raise ValueError('The account evidence contains unsupported data.')
        checked[section] = dict(entries)
    return checked


def build_evidence(host, account):
    profile = host.income_accounts.get(account)
    if not profile:
        raise ValueError('The selected account is unavailable.')
    if host.coordinator.db_path.is_relative_to(host.coordinator.repo):
        return {}
    with host.coordinator._database() as db:
        unread = db.execute('SELECT COUNT(*) FROM income_messages WHERE account_id=? AND reviewed=0',
                            (account,)).fetchone()[0]
        today = datetime.now(timezone.utc).date().isoformat()
        projects = db.execute("""SELECT COUNT(*) AS open_count,
            SUM(CASE WHEN due_date IS NOT NULL AND due_date < ? THEN 1 ELSE 0 END) AS overdue_count
            FROM private_account_projects WHERE account_id=? AND state != 'complete'""", (today, account)).fetchone()
        unlinked = db.execute("""SELECT COUNT(*) FROM income_assignments a WHERE a.account_id=?
            AND NOT EXISTS (SELECT 1 FROM private_account_projects p
                WHERE p.account_id=a.account_id AND p.thread_key=a.thread_key)""", (account,)).fetchone()[0]
        open_projects = [dict(row) for row in db.execute('''SELECT title, state, due_date
            FROM private_account_projects WHERE account_id=? AND state != 'complete'
            ORDER BY CASE WHEN due_date IS NULL THEN 1 ELSE 0 END, due_date, title COLLATE NOCASE, id''', (account,))]
    public_outcomes = host.income_accounts.completed_projects(account)
    private_outcomes = host.income_accounts.completed_private_projects(account)
    evidence = {'history': {'completed_projects': len(public_outcomes) + len(private_outcomes)}}
    # This is a disclosure option, not automatically shared account context.
    # Keep the exact profile snapshot visible for review before either AI pass.
    reviewed_profile = {key: profile[key] for key in ('title', 'purpose', 'status', 'platforms')}
    try:
        evidence.update(checked_evidence({'profile': reviewed_profile}))
    except ValueError:
        # Never offer an obvious credential or malformed profile for disclosure.
        pass
    evidence['commitments'] = {'unreviewed_messages': unread, 'open_private_projects': projects['open_count'],
                               'overdue_private_projects': projects['overdue_count'] or 0,
                               'assignments_without_project': unlinked}
    notes = [{'category': row['category'], 'text': row['body'][:600]}
             for row in host.account_notes.list(account) if row['status'] == 'active'][:5]
    if notes:
        from .runner import SENSITIVE_TEXT
        # Never offer an obvious credential for disclosure; the owner still reviews all remaining text.
        notes = [note for note in notes if not SENSITIVE_TEXT.search(note['text'])]
        if notes:
            evidence['notes'] = {'items': notes}
    from .runner import SENSITIVE_TEXT
    open_work = [{'title': row['title'], 'state': row['state'], 'due': row['due_date'] or ''}
                 for row in open_projects if isinstance(row['title'], str) and not SENSITIVE_TEXT.search(row['title'])]
    if open_work:
        evidence['open_work'] = {'items': open_work[:20], 'omitted': len(open_projects) - min(len(open_work), 20)}
    completed_work = []
    outcomes = [*public_outcomes,
                *[dict(row, description=row.get('notes', '')) for row in private_outcomes]]
    outcomes.sort(key=lambda row: row.get('completed_at', '') if isinstance(row, dict) else '', reverse=True)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        project = {key: row.get(key) for key in ('id', 'title', 'description')}
        limits = {'id': 80, 'title': 180, 'description': 600}
        if all(isinstance(value, str) and value.strip() and not SENSITIVE_TEXT.search(value)
               for value in project.values()):
            completed_work.append({key: value[:limits[key]] for key, value in project.items()})
        if len(completed_work) == 5:
            break
    if completed_work:
        evidence['completed_work'] = {'items': completed_work}
    from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy
    franchises = host.income_accounts.list()
    if any(row.get('parent_id') for row in franchises):
        records, _ = host.coordinator._catalog()
        graph = FranchiseHierarchy([*records.values(), *host.income_accounts.private_hierarchy_records()], franchises)
        children = {}
        for ident, parent in graph.parents.items():
            children.setdefault(parent, []).append(ident)
        descendants = [account]
        for ident in descendants:
            descendants.extend(children.get(ident, ()))
        scoped = set(descendants[1:])
        visible = [{'title': row['title'], 'status': row['status']} for row in franchises
                   if row['id'] in scoped and not SENSITIVE_TEXT.search(row['title'])]
        if visible:
            evidence['subfranchises'] = {'items': visible[:20],
                                        'omitted': len(scoped & graph.franchises) - len(visible[:20])}
    if host.content_history.supports(account):
        platforms = host.content_history.summary(account)
        comparable, growing = host.content_history.progression(account)
        evidence['content'] = {
            'platforms': len(platforms),
            'publications': sum(row['publications'] for row in platforms),
            'platforms_with_measurements': sum(bool(row['observations']) for row in platforms),
            'platforms_with_active_monetization': sum(
                (row['monetization'] or {}).get('status') == 'active' for row in platforms),
            'measured_metrics': sorted({metric for row in platforms for metric in row['observations']
                                        if metric in METRICS}),
            'publications_with_comparable_metrics': comparable,
            'publications_with_metric_growth': growing,
        }
    if host.finances.available:
        totals = list(host.finances.report(account.replace('-', ':', 1))['amounts'].values())
        observed = [row['contribution'] for row in totals
                    if any(row.get(key, 0) for key in ('revenue', 'direct_cost', 'fee', 'refund'))]
        directions = {('positive' if value > 0 else 'negative' if value < 0 else 'break even')
                      for value in observed}
        evidence['finances'] = {
            'earned_income_recorded': any(row.get('revenue', 0) > 0 for row in totals),
            'received_payment_recorded': any(row.get('payment', 0) > 0 for row in totals),
            'outstanding_invoices_recorded': any(row.get('outstanding', 0) > 0 for row in totals),
            'operating_contribution': ('mixed' if len(directions) > 1 else next(iter(directions), 'unmeasured')),
        }
    # Show only complete, numeric snapshots for explicit per-review disclosure.
    import json
    from .social_checks import ENDPOINTS
    with host.coordinator._database() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='account_schedule_runs'").fetchone():
            for kind, (_, _, keys) in ENDPOINTS.items():
                latest = db.execute("""SELECT report,started FROM account_schedule_runs WHERE account_id=?
                    AND kind=? AND status='complete' ORDER BY rowid DESC LIMIT 1""",(account,kind)).fetchone()
                if latest:
                    section = kind + '_statistics'
                    metrics = json.loads(latest['report'])
                    if all(key in metrics for key in keys):
                        evidence[section] = dict(zip(FIELDS[section], [metrics[key] for key in keys]+[int(latest['started'])]))
    return checked_evidence(evidence)
