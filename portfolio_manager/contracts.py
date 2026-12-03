"""Private opportunities, confirmed paid agreements, and finite deliveries."""
from decimal import Decimal
import json
import re
from uuid import uuid4

from .applications import _application_url, _now, _text
from .private_projects import PrivateProjects, _due, _title


CONTRACT_NICHES = {'paid-work/freelancing-and-contracts', 'paid-work/direct-business-opportunities'}
KINDS = {'fixed': 'Fixed-price contract', 'recurring': 'Recurring contract', 'funded': 'Funded development',
         'existing': 'Existing customer', 'direct': 'Direct business opportunity'}
STAGES = {'discovered': 'Discovered', 'reviewed': 'Reviewed', 'proposal': 'Proposal prepared',
          'agreed': 'Agreement confirmed', 'closed': 'Closed'}
EVIDENCE = {'compensation': 'Compensation and evidence', 'scope': 'Scope and deliverables',
            'effort': 'Implementation effort', 'skills': 'Required skills', 'fees': 'Fees and costs',
            'customer': 'Customer legitimacy', 'likelihood': 'Likelihood of winning work',
            'risk': 'Scams, deposit requests, and other risks'}


def parse_findings(text):
    """Accept a JSON array or a single fenced JSON block in a research report."""
    if not isinstance(text, str) or len(text) > 250_000:
        raise ValueError('Paste a research report of at most 250,000 characters.')
    blocks = re.findall(r'(?ms)^```json[ \t]*\r?\n(.*?)^```[ \t]*$', text)
    if len(blocks) > 1:
        raise ValueError('The report has multiple JSON blocks; paste the intended array only.')
    try:
        value = json.loads(blocks[0] if blocks else text.strip())
    except (ValueError, TypeError) as error:
        raise ValueError('Paste a valid JSON array or a report with one fenced JSON block.') from error
    if not isinstance(value, list):
        raise ValueError('The findings must be a JSON array.')
    return value


class Contracts:
    def __init__(self, private_projects):
        self.projects = private_projects
        self.coordinator = private_projects.coordinator
        self.available = private_projects.available
        if self.available:
            with self.coordinator._database(write=True) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS contract_opportunities (
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES income_accounts(id),
                    kind TEXT NOT NULL, title TEXT NOT NULL, customer TEXT NOT NULL, source TEXT NOT NULL,
                    identity TEXT NOT NULL, stage TEXT NOT NULL, evidence TEXT NOT NULL, agreement TEXT,
                    revision INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL, UNIQUE(account_id,identity)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS contract_deliveries (
                    project_id TEXT PRIMARY KEY REFERENCES private_account_projects(id),
                    contract_id TEXT NOT NULL REFERENCES contract_opportunities(id),
                    delivery_key TEXT NOT NULL, scope TEXT NOT NULL, acceptance TEXT NOT NULL DEFAULT '',
                    feedback TEXT NOT NULL DEFAULT '', accepted_at TEXT, UNIQUE(contract_id,delivery_key)
                )""")

    def _require(self):
        if not self.available:
            raise ValueError('Contract tracking requires private controller state outside the checkout.')

    @staticmethod
    def _item(db, account, ident, revision=None):
        row = db.execute('SELECT * FROM contract_opportunities WHERE account_id=? AND id=?',
                         (account, ident)).fetchone()
        if not row:
            raise ValueError('This opportunity is unavailable in the selected account.')
        if revision is not None and row['revision'] != revision:
            raise ValueError('The opportunity changed. Reload it before saving.')
        return row

    def _niches(self):
        _, niches = self.coordinator._catalog()
        return {item['id'] for item in niches if any(item['path'] == root or item['path'].startswith(root + '/')
                                                   for root in CONTRACT_NICHES)}

    def add(self, account, *, kind, title, customer, source=''):
        self._require()
        if kind not in KINDS:
            raise ValueError('Choose an opportunity type.')
        title, customer = _title(title), _text(customer, 'a customer or business', 180)
        if not isinstance(source, str):
            raise ValueError('Enter a source URL or leave it blank.')
        url = _application_url(source) if source.strip() else ''
        posted = kind in {'fixed', 'recurring', 'funded'}
        if posted and not url:
            raise ValueError('Provide the original posting URL for this opportunity.')
        identity = json.dumps([url] if posted else [customer.casefold(), title.casefold()], ensure_ascii=False)
        niches = self._niches()
        with self.coordinator._database(write=True) as db:
            owner = db.execute('SELECT niche_id FROM income_accounts WHERE id=?', (account,)).fetchone()
            if not owner or owner['niche_id'] not in niches:
                raise ValueError('Select an account in Freelancing & Contracts or Direct Business Opportunities.')
            existing = db.execute('SELECT id FROM contract_opportunities WHERE account_id=? AND identity=?',
                                  (account, identity)).fetchone()
            if existing:
                return existing['id']
            ident = uuid4().hex
            db.execute("""INSERT INTO contract_opportunities(id,account_id,kind,title,customer,source,identity,
                          stage,evidence,updated) VALUES (?,?,?,?,?,?,?,'discovered','{}',?)""",
                       (ident, account, kind, title, customer, url, identity, _now()))
            return ident

    def import_findings(self, account, findings):
        """Import a validated batch as unverified local leads, without overwriting existing work."""
        self._require()
        if not isinstance(findings, list) or not 1 <= len(findings) <= 50:
            raise ValueError('Provide between 1 and 50 opportunity findings.')
        prepared, identities = [], set()
        for item in findings:
            if not isinstance(item, dict) or set(item) != {'kind', 'title', 'customer', 'source', 'evidence'}:
                raise ValueError('Each finding needs kind, title, customer, source and evidence.')
            kind = item['kind']
            if kind not in KINDS:
                raise ValueError('Choose a supported opportunity type.')
            title = _title(item['title'])
            customer = _text(item['customer'], 'a customer or business', 180)
            source = item['source']
            if not isinstance(source, str):
                raise ValueError('Enter a source URL or leave it blank.')
            url = _application_url(source) if source.strip() else ''
            posted = kind in {'fixed', 'recurring', 'funded'}
            if posted and not url:
                raise ValueError('Provide the original posting URL for this opportunity.')
            evidence = item['evidence']
            if not isinstance(evidence, dict) or set(evidence) - set(EVIDENCE):
                raise ValueError('Use the supported opportunity evidence fields.')
            facts = {key: _text(value, EVIDENCE[key].lower(), 1600, multiline=True)
                     for key, value in evidence.items()}
            identity = json.dumps([url] if posted else [customer.casefold(), title.casefold()], ensure_ascii=False)
            if identity in identities:
                raise ValueError('The batch contains duplicate opportunities.')
            identities.add(identity)
            prepared.append((kind, title, customer, url, identity, json.dumps(facts, ensure_ascii=False)))
        niches = self._niches()
        results = []
        with self.coordinator._database(write=True) as db:
            owner = db.execute('SELECT niche_id FROM income_accounts WHERE id=?', (account,)).fetchone()
            if not owner or owner['niche_id'] not in niches:
                raise ValueError('Select an account in Freelancing & Contracts or Direct Business Opportunities.')
            for kind, title, customer, url, identity, facts in prepared:
                existing = db.execute('SELECT id FROM contract_opportunities WHERE account_id=? AND identity=?',
                                      (account, identity)).fetchone()
                if existing:
                    results.append({'id': existing['id'], 'created': False})
                    continue
                ident = uuid4().hex
                db.execute("""INSERT INTO contract_opportunities(id,account_id,kind,title,customer,source,identity,
                              stage,evidence,updated) VALUES (?,?,?,?,?,?,?,'discovered',?,?)""",
                           (ident, account, kind, title, customer, url, identity, facts, _now()))
                results.append({'id': ident, 'created': True})
        return results

    def list(self, account):
        self._require()
        with self.coordinator._database() as db:
            return [dict(row) for row in db.execute("""SELECT id,title,customer,stage FROM contract_opportunities
                         WHERE account_id=? ORDER BY updated DESC,rowid DESC""", (account,))]

    def get(self, account, ident):
        self._require()
        with self.coordinator._database() as db:
            row = dict(self._item(db, account, ident))
            row['evidence'] = json.loads(row['evidence'])
            row['agreement'] = json.loads(row['agreement']) if row['agreement'] else None
            row['deliveries'] = [dict(item) for item in db.execute("""SELECT d.*,p.title,p.state,p.due_date
                  FROM contract_deliveries d JOIN private_account_projects p ON p.id=d.project_id
                  WHERE d.contract_id=? ORDER BY p.title COLLATE NOCASE""", (ident,))]
            return row

    @staticmethod
    def _change(db, ident, stage, *, evidence, agreement):
        db.execute("""UPDATE contract_opportunities SET stage=?,evidence=?,agreement=?,
                      updated=?,revision=revision+1 WHERE id=?""", (stage, evidence, agreement, _now(), ident))

    def review(self, account, ident, *, revision, evidence):
        self._require()
        if not isinstance(evidence, dict) or evidence.keys() != EVIDENCE.keys():
            raise ValueError('Review all opportunity evidence fields, including unresolved questions.')
        facts = {key: _text(evidence[key], label.lower(), 1600, multiline=True) for key, label in EVIDENCE.items()}
        with self.coordinator._database(write=True) as db:
            row = self._item(db, account, ident, revision)
            if row['stage'] not in {'discovered', 'reviewed', 'proposal'}:
                raise ValueError('The review is part of this saved agreement or closed opportunity.')
            self._change(db, ident, 'reviewed', evidence=json.dumps(facts), agreement=None)

    def move(self, account, ident, *, revision, stage):
        self._require()
        with self.coordinator._database(write=True) as db:
            row = self._item(db, account, ident, revision)
            allowed = {'discovered': {'closed'}, 'reviewed': {'proposal', 'closed'},
                       'proposal': {'closed'}, 'closed': {'discovered'}}
            if stage not in allowed.get(row['stage'], set()):
                raise ValueError('Choose an available opportunity status.')
            self._change(db, ident, stage, evidence=row['evidence'], agreement=None)

    def agree(self, account, ident, *, revision, reference, scope, amount, currency, terms, confirmed):
        self._require()
        if confirmed is not True:
            raise ValueError('Confirm that a real paying agreement exists.')
        if (not isinstance(amount, str) or not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,6})?', amount)
                or Decimal(amount) <= 0):
            raise ValueError('Enter the positive agreed compensation.')
        if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
            raise ValueError('Enter a three-letter currency code.')
        agreement = dict(reference=_text(reference, 'agreement evidence or reference', 1000, multiline=True),
                         scope=_text(scope, 'the agreed scope', 5000, multiline=True),
                         amount=amount, currency=currency,
                         terms=_text(terms, 'payment units, timing, and conditions', 2000, multiline=True),
                         recorded_at=_now())
        with self.coordinator._database(write=True) as db:
            row = self._item(db, account, ident, revision)
            if row['stage'] not in {'reviewed', 'proposal'}:
                raise ValueError('Review the opportunity before recording its agreement.')
            self._change(db, ident, 'agreed', evidence=row['evidence'], agreement=json.dumps(agreement))

    def create_delivery(self, account, ident, *, revision, title, due, scope):
        self._require()
        title, due = _title(title), _due(due)
        scope = _text(scope, 'the agreed deliverable and acceptance criteria', 8000, multiline=True)
        key = title.casefold()
        with self.coordinator._database(write=True) as db:
            contract = self._item(db, account, ident, revision)
            if contract['stage'] != 'agreed' or not contract['agreement']:
                raise ValueError('Record the paying agreement before creating a delivery project.')
            prior = db.execute("""SELECT project_id,scope FROM contract_deliveries
                                  WHERE contract_id=? AND delivery_key=?""", (ident, key)).fetchone()
            if prior:
                if prior['scope'] != scope:
                    raise ValueError('A deliverable with this name already exists. Review it before creating another.')
                return prior['project_id']
            project = PrivateProjects._insert(db, account, None, title, due, ident)
            db.execute("""INSERT INTO contract_deliveries(project_id,contract_id,delivery_key,scope)
                          VALUES (?,?,?,?)""", (project, ident, key, scope))
            return project

    def record_acceptance(self, project, *, revision, evidence, feedback):
        self._require()
        evidence = _text(evidence, 'observed customer acceptance evidence', 5000, multiline=True)
        if feedback:
            feedback = _text(feedback, 'customer feedback', 3000, multiline=True)
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT revision,state FROM private_account_projects WHERE id=?', (project,)).fetchone()
            if not row or revision != row['revision']:
                raise ValueError('The delivery project changed. Reload it before saving.')
            if row['state'] == 'complete':
                raise ValueError('Reopen the saved project before editing acceptance.')
            changed = db.execute('UPDATE contract_deliveries SET acceptance=?,feedback=?,accepted_at=? WHERE project_id=?',
                                 (evidence, feedback, _now(), project))
            if not changed.rowcount:
                raise ValueError('This project has no contract delivery.')
            db.execute('UPDATE private_account_projects SET revision=revision+1 WHERE id=?', (project,))
