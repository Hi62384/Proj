"""Ledger arithmetic, privacy, scopes, and idempotent invoice settlement."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portfolio_manager.accounts import Accounts
from portfolio_manager.coordinator import Coordinator
from portfolio_manager.finances import Finances, SCALE
from portfolio_manager.tests.test_runner import _record


class FinanceTests(unittest.TestCase):
    def setUp(self):
        sandbox = TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.repo = self.root / 'repo'
        self.project = _record(self.repo, 'FAKE-001').relative_to(self.repo).as_posix()
        self.accounts = Accounts(Coordinator(self.repo, self.root / 'private' / 'coordinator.sqlite3'))
        self.finance = Finances(self.accounts)
        self.niche = 'business_portfolio/niches/demo'

    def _record(self, selection, kind, reference, amount, **options):
        return self.finance.record(selection, kind=kind, reference=reference, occurred='2026-01-15',
                                   amount=str(amount), **options)

    def test_totals_preserve_income_classes_currencies_and_effort(self):
        first = self.accounts.create('N-demo', 'One')
        second = self.accounts.create('N-demo', 'Two')
        scope = first.replace('-', ':', 1)
        for kind, amount in (
                ('expected', 1000), ('revenue', 120), ('payment', 80), ('direct_cost', '19.75'),
                ('overhead', 8), ('fee', 2), ('refund', 10), ('interest', 3), ('dividend', 5),
                ('principal', 100), ('realized', -6), ('unrealized', 25),
                ('owner_minutes', 35), ('input_tokens', 250)):
            self._record(scope, kind, kind + '-source', amount, cadence='recurring')
        self._record(scope, 'revenue', 'one-off', '20.25')
        self._record(second.replace('-', ':', 1), 'revenue', 'second', 99, currency='USD')
        self._record(self.project, 'payment', 'unowned', 42)
        report = self.finance.report(scope)
        self.assertEqual(report['effort'], {'input_tokens': 250, 'owner_minutes': 35})
        amounts = report['amounts']['CAD']
        for key, value in {'revenue': 140.25, 'payment': 80, 'expected': 1000, 'recurring': 128,
                           'one_time': 20.25, 'contribution': 108.5, 'profit': 102.5,
                           'principal': 100, 'realized': -6, 'unrealized': 25}.items():
            self.assertEqual(amounts[key], int(value * SCALE))
        self.assertEqual(self.finance.report(self.project)['amounts']['CAD']['payment'], 42 * SCALE)
        totals = self.finance.report(self.niche)['amounts']
        self.assertEqual(totals['CAD']['payment'], 122 * SCALE)
        self.assertEqual(totals['USD']['revenue'], 99 * SCALE)
        self.assertEqual(self.finance.report('.')['amounts'], totals)

    def test_monthly_recurring_metric_excludes_forecasts_one_time_and_unrealized(self):
        previous = date.today().replace(day=1) - timedelta(days=1)
        recorded = previous.isoformat()
        for kind, ref, amount, cadence in [('revenue', 'recurring', '100', 'recurring'),
                                          ('revenue', 'one-off', '40', 'one_time'),
                                          ('expected', 'forecast', '200', 'recurring'),
                                          ('unrealized', 'appreciation', '300', 'recurring')]:
            self.finance.record(self.project, kind=kind, reference=ref, occurred=recorded,
                                amount=amount, cadence=cadence)
        result = self.finance.report(self.project)['recurring_last_month']
        self.assertEqual(result['month'], previous.strftime('%Y-%m'))
        self.assertEqual(result['amounts']['CAD'], 100 * SCALE)
        self.finance.record(self.project, kind='revenue', reference='usd', occurred=recorded,
                            amount='50', cadence='recurring', currency='USD')
        self.finance.void(self.project, 'revenue', 'recurring')
        result = self.finance.report(self.project)['recurring_last_month']['amounts']
        self.assertNotIn('CAD', result)
        self.assertEqual(result['USD'], 50 * SCALE)

    def test_invoice_credit_partial_payment_and_audited_void(self):
        self._record(self.project, 'invoice', 'billing/10', 100)
        self.assertTrue(self._record(self.project, 'payment', 'payment/10', 25, invoice_ref='billing/10'))
        self.assertFalse(self._record(self.niche, 'payment', 'payment/10', 25, invoice_ref='billing/10'))
        self._record(self.niche, 'invoice_credit', 'credit/10', 15, invoice_ref='billing/10')
        with self.assertRaisesRegex(ValueError, 'exceeds the invoice balance'):
            self._record(self.niche, 'payment', 'payment/extra', 80, invoice_ref='billing/10')
        with self.assertRaisesRegex(ValueError, 'scope and currency'):
            self._record(self.niche, 'payment', 'payment/extra', 10, invoice_ref='billing/10', currency='USD')
        with self.assertRaisesRegex(ValueError, 'Correct the invoice settlements'):
            self.finance.void('.', 'invoice', 'billing/10')
        report = self.finance.report(self.project)['amounts']['CAD']
        self.assertEqual(report['outstanding'], 60 * SCALE)
        self.assertEqual(report['payment'], 25 * SCALE)
        self.finance.void(self.project, 'payment', 'payment/10')
        report = self.finance.report(self.project)
        self.assertEqual(report['amounts']['CAD']['outstanding'], 85 * SCALE)
        self.assertTrue(any(row['voided_at'] for row in report['rows'] if row['reference'] == 'payment/10'))
        with self.assertRaisesRegex(ValueError, 'already exists'):
            self._record(self.project, 'payment', 'payment/10', 30, invoice_ref='billing/10')

    def test_measured_tokens_keep_turn_attribution_and_survive_reopen(self):
        account = self.accounts.create('N-demo', 'One').replace('-', ':', 1)
        project_usage = self.finance.usage_recorder(self.project)
        account_usage = self.finance.usage_recorder(account)
        event = 'CODEX_TOKEN_USAGE'
        project_usage(event, ('thread', 'turn-1', 10, 3))
        project_usage(event, ('thread', 'turn-1', 25, 7))
        project_usage(event, ('thread', 'turn-1', 25, 7))
        project_usage(event, ('thread', 'turn-1', 10, 3))
        account_usage(event, ('thread', 'turn-1', 50, 10))
        account_usage(event, ('account-thread', 'turn-1', 40, 8))
        project_usage(event, ('thread', 'turn-2', 9, 2))
        project_usage(event, ('thread', 'invalid', True, 2))
        self._record(self.project, 'input_tokens', 'manual', 100)
        finance = Finances(self.accounts)
        self.assertEqual(finance.report(self.project)['measured_ai'],
                         {'turns': 2, 'input_tokens': 34, 'output_tokens': 9})
        self.assertEqual(finance.report(account)['measured_ai'],
                         {'turns': 1, 'input_tokens': 40, 'output_tokens': 8})
        totals = {'turns': 3, 'input_tokens': 74, 'output_tokens': 17}
        self.assertEqual(finance.report(self.niche)['measured_ai'], totals)
        self.assertEqual(finance.usage_today(), totals)
        self.assertEqual(finance.report(self.project)['effort'], {'input_tokens': 100})

    def test_inside_checkout_state_cannot_store_financial_entries(self):
        self.finance = Finances(Accounts(Coordinator(self.repo)))
        with self.assertRaisesRegex(ValueError, 'outside the checkout'):
            self._record('.', 'payment', 'provider/123', 123)
