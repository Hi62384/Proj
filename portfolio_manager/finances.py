"""Private evidence ledger and currency-preserving portfolio performance totals."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import logging
from pathlib import PurePosixPath
import re
import sqlite3

from business_portfolio.tools.project_ownership import account_owner
from .private_projects import private_project_id
from .workspace import account_selection_id


EVENTS = {
    'expected': 'Expected revenue', 'revenue': 'Earned revenue', 'payment': 'Payment received',
    'direct_cost': 'Direct expense', 'overhead': 'Overhead expense', 'refund': 'Refund paid',
    'fee': 'Fee paid', 'invoice': 'Invoice issued', 'invoice_credit': 'Invoice credit',
    'principal': 'Invested principal', 'interest': 'Interest earned', 'dividend': 'Dividend earned',
    'realized': 'Realized investment gain or loss', 'unrealized': 'Unrealized investment change',
    'owner_minutes': 'Owner minutes', 'input_tokens': 'AI input tokens', 'output_tokens': 'AI output tokens',
}
EARNED = {'revenue', 'interest', 'dividend'}
EFFORT = {'owner_minutes', 'input_tokens', 'output_tokens'}
SUMMARY = {
    'expected': 'Expected revenue', 'revenue': 'Earned operating revenue', 'payment': 'Payments received',
    'direct_cost': 'Direct expenses', 'overhead': 'Overhead expenses', 'fee': 'Fees', 'refund': 'Refunds',
    'contribution': 'Net operating contribution', 'profit': 'Net realized profit',
    'outstanding': 'Outstanding invoices', 'recurring': 'Earned recurring income',
    'one_time': 'Earned one-time income', 'principal': 'Invested principal', 'interest': 'Interest',
    'dividend': 'Dividends', 'realized': 'Realized investment gains or losses',
    'unrealized': 'Unrealized investment changes',
}
SCALE = 1_000_000
_logger = logging.getLogger(__name__)


def format_amount(units):
    return format(Decimal(units) / SCALE, ',.6f').rstrip('0').rstrip('.')


def _amount(text, kind):
    if not isinstance(text, str) or not re.fullmatch(r'-?\d{1,10}(?:\.\d{1,6})?', text.strip()):
        raise ValueError('Enter a number with up to six decimal places.')
    value = Decimal(text.strip())
    if value == 0 or (value < 0 and kind not in {'realized', 'unrealized'}):
        raise ValueError('Enter a nonzero amount. Only investment gains and changes can be negative.')
    if kind in EFFORT and value != value.to_integral_value():
        raise ValueError('Enter a whole number of minutes or tokens.')
    return int(value * SCALE)


def _private_text(value, label, maximum, *, required=False):
    if not isinstance(value, str) or len(value.strip()) > maximum or any(ord(c) < 32 for c in value):
        raise ValueError(f'Enter {label} on one line, within {maximum} characters.')
    value = value.strip()
    if required and not value:
        raise ValueError(f'Enter {label}.')
    return value


@dataclass(frozen=True)
class LedgerScope:
    title: str
    niche_ids: tuple | None = None
    niche_id: str | None = None
    account_id: str | None = None
    project_id: str | None = None

    def filter(self):
        if self.project_id:
            return 'project_id = ?', (self.project_id,)
        if self.account_id:
            return 'account_id = ?', (self.account_id,)
        if self.niche_ids:
            slots = ','.join('?' for _ in self.niche_ids)
            return f'niche_id IN ({slots})', self.niche_ids
        return '1=1', ()


class Finances:
    def __init__(self, accounts):
        self.accounts = accounts
        self.coordinator = accounts.coordinator
        self.available = not self.coordinator.db_path.is_relative_to(self.coordinator.repo)
        if self.available:
            with self.coordinator._database(write=True) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS private_ledger (
                    kind TEXT NOT NULL, reference TEXT NOT NULL, date TEXT NOT NULL, currency TEXT NOT NULL,
                    units INTEGER NOT NULL, cadence TEXT NOT NULL, invoice_ref TEXT NOT NULL, note TEXT NOT NULL,
                    niche_id TEXT, account_id TEXT, project_id TEXT, voided_at TEXT,
                    PRIMARY KEY(kind, reference)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS managed_token_usage (
                    thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, date TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
                    niche_id TEXT, account_id TEXT, project_id TEXT,
                    PRIMARY KEY(thread_id, turn_id)
                )""")
                db.execute('CREATE INDEX IF NOT EXISTS managed_token_usage_date ON managed_token_usage(date)')

    def scope(self, selection):
        private_id = private_project_id(selection)
        if private_id:
            with self.coordinator._database() as db:
                row = db.execute("""SELECT p.title,p.account_id,a.niche_id FROM private_account_projects p
                                    JOIN income_accounts a ON a.id=p.account_id WHERE p.id=?""",
                                 (private_id,)).fetchone()
            if not row:
                raise ValueError('The selected private project is unavailable.')
            return LedgerScope(row['title'], niche_id=row['niche_id'],
                               account_id=row['account_id'], project_id=private_id)
        account_id = account_selection_id(selection)
        if account_id:
            account = self.accounts.get(account_id)
            if not account:
                raise ValueError('The selected account is unavailable.')
            return LedgerScope(account['title'], niche_id=account['niche_id'], account_id=account_id)
        if selection in {'.', 'business_portfolio', 'business_portfolio/niches'}:
            return LedgerScope('Portfolio')
        portfolio_path = PurePosixPath('business_portfolio')
        selected = PurePosixPath(selection)
        records, niches = self.coordinator._catalog()
        for project in records.values():
            if selected == portfolio_path / project['path']:
                return self._project_scope(project, records)
        for niche in niches:
            path = portfolio_path / 'niches' / niche['path']
            if selected == path:
                descendants = tuple(row['id'] for row in niches
                                    if (portfolio_path / 'niches' / row['path']).is_relative_to(path))
                return LedgerScope(niche['title'], descendants, niche['id'])
        return LedgerScope('Portfolio')

    @staticmethod
    def _project_scope(project, records):
        return LedgerScope(project['title'], niche_id=project['niche_id'],
                           account_id=account_owner(project, records), project_id=project['id'])

    def usage_recorder(self, selection, *, project_id=None):
        """Capture attribution once before dispatch and keep telemetry failures local."""
        if not self.available:
            return lambda _event, _value: None
        try:
            if project_id:
                records, _ = self.coordinator._catalog()
                scope = self._project_scope(records[project_id], records)
            else:
                scope = self.scope(selection)
        except (KeyError, OSError, ValueError, RuntimeError, sqlite3.Error):
            _logger.warning('Managed Codex usage attribution was unavailable.')
            return lambda _event, _value: None

        def record(event, value):
            if event != 'CODEX_TOKEN_USAGE':
                return
            if not isinstance(value, tuple) or len(value) != 4:
                return
            thread_id, turn_id, inputs, outputs = value
            if not all(isinstance(key, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key)
                       for key in (thread_id, turn_id)):
                return
            if not all(type(count) is int and 0 <= count < 2**62 for count in (inputs, outputs)):
                return
            try:
                with self.coordinator._database(write=True) as db:
                    db.execute("""INSERT INTO managed_token_usage VALUES (?,?,?,?,?,?,?,?)
                        ON CONFLICT(thread_id, turn_id) DO UPDATE SET
                          input_tokens=excluded.input_tokens, output_tokens=excluded.output_tokens
                        WHERE excluded.input_tokens >= managed_token_usage.input_tokens
                          AND excluded.output_tokens >= managed_token_usage.output_tokens
                          AND (excluded.input_tokens > managed_token_usage.input_tokens
                               OR excluded.output_tokens > managed_token_usage.output_tokens)
                          AND excluded.niche_id IS managed_token_usage.niche_id
                          AND excluded.account_id IS managed_token_usage.account_id
                          AND excluded.project_id IS managed_token_usage.project_id""",
                               (thread_id, turn_id, self._usage_date(), inputs, outputs,
                                scope.niche_id, scope.account_id, scope.project_id))
            except (OSError, sqlite3.Error):
                _logger.warning('A managed Codex usage update could not be saved.')
        return record

    @staticmethod
    def _usage_date():
        return datetime.now(timezone.utc).date().isoformat()

    @staticmethod
    def _usage_totals(db, predicate, values):
        return dict(db.execute(f"""SELECT COUNT(*) AS turns, COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens FROM managed_token_usage WHERE {predicate}""",
                               values).fetchone())

    def usage_today(self):
        if not self.available:
            return None
        with self.coordinator._database() as db:
            return self._usage_totals(db, 'date=?', (self._usage_date(),))

    def _check_available(self):
        if not self.available:
            raise ValueError('Financial tracking requires private controller state outside the checkout.')

    def record(self, selection, *, kind, reference, occurred, amount, currency='CAD', cadence='one_time',
               invoice_ref='', note=''):
        self._check_available()
        if kind not in EVENTS:
            raise ValueError('Choose a ledger event type.')
        reference = _private_text(reference, 'a unique event reference', 160, required=True)
        invoice_ref = _private_text(invoice_ref, 'an invoice reference', 160)
        note = _private_text(note, 'a private note', 350)
        try:
            recorded_date = date.fromisoformat(occurred).isoformat()
        except (ValueError, TypeError):
            raise ValueError('Enter a date in YYYY-MM-DD format.') from None
        if recorded_date != occurred:
            raise ValueError('Enter a date in YYYY-MM-DD format.')
        if kind in EFFORT:
            currency = ''
        elif not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
            raise ValueError('Use a three-letter currency code such as CAD.')
        if kind not in EARNED:
            cadence = ''
        elif cadence not in {'recurring', 'one_time'}:
            raise ValueError('Choose recurring or one-time earned income.')
        if invoice_ref and kind not in {'payment', 'invoice_credit'}:
            raise ValueError('Only a received payment or an invoice credit can settle an invoice.')
        if kind == 'invoice_credit' and not invoice_ref:
            raise ValueError('An invoice credit needs the original invoice reference.')
        units = _amount(amount, kind)
        scope = self.scope(selection)
        predicate, values = scope.filter()
        with self.coordinator._database(write=True) as db:
            attribution = (scope.niche_id, scope.account_id, scope.project_id)
            if invoice_ref:
                invoice = db.execute(f"""SELECT * FROM private_ledger WHERE kind='invoice'
                                     AND reference=? AND voided_at IS NULL AND ({predicate})""",
                                     (invoice_ref, *values)).fetchone()
                if not invoice or invoice['currency'] != currency:
                    raise ValueError('Choose an active invoice in this scope and currency.')
                if recorded_date < invoice['date']:
                    raise ValueError('An invoice settlement cannot predate its invoice.')
                attribution = tuple(invoice[name] for name in ('niche_id', 'account_id', 'project_id'))
            payload = (recorded_date, currency, units, cadence, invoice_ref, note, *attribution)
            existing = db.execute('SELECT * FROM private_ledger WHERE kind=? AND reference=?',
                                  (kind, reference)).fetchone()
            if existing:
                if existing['voided_at'] is None and tuple(existing)[2:-1] == payload:
                    return False
                raise ValueError('This event reference already exists. Use a unique reference for the new entry.')
            if invoice_ref:
                settlements = db.execute('SELECT units FROM private_ledger WHERE invoice_ref=? AND voided_at IS NULL',
                                         (invoice_ref,))
                if units + sum(row['units'] for row in settlements) > invoice['units']:
                    raise ValueError('This amount exceeds the invoice balance. Split out any unapplied payment.')
            db.execute('INSERT INTO private_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)', (kind, reference, *payload))
            return True

    def void(self, selection, kind, reference):
        self._check_available()
        predicate, values = self.scope(selection).filter()
        with self.coordinator._database(write=True) as db:
            if kind == 'invoice' and db.execute(
                    'SELECT 1 FROM private_ledger WHERE invoice_ref=? AND voided_at IS NULL',
                    (reference,)).fetchone():
                raise ValueError('Correct the invoice settlements before voiding the invoice.')
            cursor = db.execute(f"""UPDATE private_ledger SET voided_at=? WHERE kind=? AND reference=?
                                AND ({predicate}) AND voided_at IS NULL""",
                                (datetime.now(timezone.utc).isoformat(), kind, reference, *values))
            if not cursor.rowcount:
                raise ValueError('The selected active ledger entry is unavailable.')

    def report(self, selection):
        self._check_available()
        scope = self.scope(selection)
        predicate, values = scope.filter()
        with self.coordinator._database() as db:
            rows = [dict(row) for row in db.execute(
                f'SELECT * FROM private_ledger WHERE {predicate} ORDER BY date DESC, rowid DESC', values)]
            measured_ai = self._usage_totals(db, predicate, values)
        amounts = defaultdict(lambda: defaultdict(int))
        effort = defaultdict(int)
        today = date.today()
        previous_month = (today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
        recurring_last_month = defaultdict(int)
        for row in rows:
            if row['voided_at']:
                continue
            kind, units = row['kind'], row['units']
            if (row['date'].startswith(previous_month) and kind in EARNED
                    and row['cadence'] == 'recurring'):
                recurring_last_month[row['currency']] += units
            if kind in EFFORT:
                effort[kind] += units // SCALE
                continue
            total = amounts[row['currency']]
            total[kind] += units
            if kind in EARNED:
                total[row['cadence']] += units
            if kind == 'invoice':
                total['outstanding'] += units
            elif row['invoice_ref']:
                total['outstanding'] -= units
        for total in amounts.values():
            total['contribution'] = total['revenue'] - total['direct_cost'] - total['fee'] - total['refund']
            total['profit'] = (total['contribution'] - total['overhead'] + total['interest']
                               + total['dividend'] + total['realized'])
        return {'title': scope.title, 'amounts': {currency: dict(total) for currency, total in amounts.items()},
                'effort': dict(effort), 'measured_ai': measured_ai, 'rows': rows[:200],
                'recurring_last_month': {'month': previous_month, 'amounts': dict(recurring_last_month)}}
