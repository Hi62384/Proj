"""Derive disclosure-ready management signals from private account records."""
from .content_history import METRICS


FIELDS = {
    'history': {'completed_projects': int},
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
            if rule is bool:
                valid = type(item) is bool
            elif rule is int:
                valid = type(item) is int and 0 <= item <= 10_000_000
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
    if not host.income_accounts.get(account):
        raise ValueError('The selected account is unavailable.')
    if host.coordinator.db_path.is_relative_to(host.coordinator.repo):
        return {}
    with host.coordinator._database() as db:
        completed = db.execute("""SELECT COUNT(*) FROM income_account_history
            WHERE account_id=? AND kind='project_completed'""", (account,)).fetchone()[0]
    evidence = {'history': {'completed_projects': completed}}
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
    return checked_evidence(evidence)
