"""Ledger arithmetic, privacy, scopes, and idempotent invoice settlement."""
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

    def test_inside_checkout_state_cannot_store_financial_entries(self):
        self.finance = Finances(Accounts(Coordinator(self.repo)))
        with self.assertRaisesRegex(ValueError, 'outside the checkout'):
            self._record('.', 'payment', 'provider/123', 123)
