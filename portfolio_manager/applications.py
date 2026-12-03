"""Private remote-employment pipeline with recorded evidence and handoffs."""
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4


EMPLOYMENT_NICHE = 'paid-work/remote-employment'
STAGES = {
    'discovered': 'Discovered', 'verified': 'Verified', 'prepared': 'Application prepared',
    'applied': 'Applied', 'awaiting': 'Awaiting response', 'interviewing': 'Interviewing',
    'accepted': 'Accepted', 'rejected': 'Rejected', 'expired': 'Expired',
}
EVIDENCE = {
    'legitimacy': 'Employer legitimacy and source', 'availability': 'Availability and date checked',
    'compensation': 'Compensation', 'qualifications': 'Required qualifications',
    'geography': 'Geographic eligibility', 'canada': 'Canadian employment eligibility',
    'hours': 'Expected hours', 'flexibility': 'Schedule flexibility',
    'responsibilities': 'Responsibilities', 'ai_policy': 'AI-use policy',
    'confidentiality': 'Confidentiality requirements', 'involvement': 'Personal involvement',
    'cost_risk': 'Application costs and risks',
}
TRANSITIONS = {
    'discovered': ('rejected', 'expired'),
    'verified': ('prepared', 'rejected', 'expired'),
    'prepared': ('applied', 'rejected', 'expired'),
    'applied': ('awaiting', 'interviewing', 'accepted', 'rejected', 'expired'),
    'awaiting': ('interviewing', 'accepted', 'rejected', 'expired'),
    'interviewing': ('accepted', 'rejected', 'expired'),
    'accepted': (), 'rejected': ('discovered',), 'expired': ('discovered',),
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _text(value, label, maximum, *, multiline=False):
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum
            or any(ord(c) < 32 and not (multiline and c in '\t\n\r') for c in value)):
        raise ValueError(f'Enter {label} of up to {maximum} characters.')
    return value.strip()


def _application_url(value):
    value = _text(value, 'a direct HTTPS application URL', 2000)
    try:
        url = urlsplit(value)
        if (url.scheme != 'https' or not url.hostname or url.username or url.password
                or '\\' in value or any(c.isspace() for c in value)):
            raise ValueError()
        port = url.port
    except ValueError:
        raise ValueError('Use a direct HTTPS application URL without embedded credentials.') from None
    host = url.hostname.casefold()
    if ':' in host:
        host = '[' + host + ']'
    authority = host + (f':{port}' if port not in {443, None} else '')
    return urlunsplit(('https', authority, url.path or '/', url.query, ''))


class Applications:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.available = not coordinator.db_path.is_relative_to(coordinator.repo)
        if self.available:
            with coordinator._database(write=True) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS job_applications (
                    id TEXT PRIMARY KEY, search_account TEXT NOT NULL REFERENCES income_accounts(id),
                    employer TEXT NOT NULL, title TEXT NOT NULL, direct_url TEXT NOT NULL,
                    stage TEXT NOT NULL, evidence TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL, UNIQUE(search_account,direct_url)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS job_application_events (
                    application TEXT NOT NULL REFERENCES job_applications(id), stage TEXT NOT NULL,
                    detail TEXT NOT NULL, occurred TEXT NOT NULL
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS job_employment_accounts (
                    application TEXT PRIMARY KEY REFERENCES job_applications(id),
                    account_id TEXT NOT NULL UNIQUE REFERENCES income_accounts(id)
                )""")

    def _require_private(self):
        if not self.available:
            raise ValueError('Applications require controller state outside the checkout.')

    @staticmethod
    def _account(db, ident):
        result = db.execute('SELECT * FROM income_accounts WHERE id=?', (ident,)).fetchone()
        if not result or db.execute('SELECT 1 FROM job_employment_accounts WHERE account_id=?', (ident,)).fetchone():
            raise ValueError('Select an ongoing job-search account.')
        return result

    @staticmethod
    def _event(db, ident, stage, detail):
        db.execute('INSERT INTO job_application_events VALUES (?,?,?,?)', (ident, stage, detail, _now()))

    @staticmethod
    def _entry(db, account, ident, revision=None):
        row = db.execute('SELECT * FROM job_applications WHERE search_account=? AND id=?',
                         (account, ident)).fetchone()
        if not row:
            raise ValueError('This opening is unavailable in the selected account.')
        if revision is not None and row['revision'] != revision:
            raise ValueError('This opening changed. Reload it before saving.')
        return row

    def _validated_account(self, db, account, niche_ids):
        row = self._account(db, account)
        if row['niche_id'] not in niche_ids:
            raise ValueError('Select an account in Remote Employment to track openings.')
        return row

    def _employment_niches(self):
        _, niches = self.coordinator._catalog()
        return {row['id'] for row in niches
                if row['path'] == EMPLOYMENT_NICHE or row['path'].startswith(EMPLOYMENT_NICHE + '/')}

    def is_employment_account(self, account):
        if not self.available:
            return False
        with self.coordinator._database() as db:
            return db.execute('SELECT 1 FROM job_employment_accounts WHERE account_id=?', (account,)).fetchone() is not None

    def add(self, account, employer, title, url):
        self._require_private()
        employer, title = _text(employer, 'an employer', 160), _text(title, 'a job title', 180)
        url = _application_url(url)
        valid_niches = self._employment_niches()
        with self.coordinator._database(write=True) as db:
            self._validated_account(db, account, valid_niches)
            prior = db.execute('SELECT id FROM job_applications WHERE search_account=? AND direct_url=?',
                               (account, url)).fetchone()
            if prior:
                return prior['id']
            ident = uuid4().hex
            db.execute("""INSERT INTO job_applications(id,search_account,employer,title,direct_url,stage,evidence,updated_at)
                          VALUES (?,?,?,?,?,'discovered','{}',?)""", (ident, account, employer, title, url, _now()))
            self._event(db, ident, 'discovered', 'Opening saved by the owner.')
            return ident

    def import_findings(self, account, findings):
        """Save a complete batch as discovered leads without changing existing applications."""
        self._require_private()
        if not isinstance(findings, list) or not 1 <= len(findings) <= 50:
            raise ValueError('Provide between 1 and 50 job findings.')
        prepared, urls = [], set()
        for item in findings:
            if not isinstance(item, dict) or set(item) != {'employer', 'title', 'direct_url', 'evidence'}:
                raise ValueError('Each finding needs employer, title, direct_url and evidence.')
            employer = _text(item['employer'], 'an employer', 160)
            title = _text(item['title'], 'a job title', 180)
            url = _application_url(item['direct_url'])
            if url in urls:
                raise ValueError('The batch contains duplicate application URLs.')
            urls.add(url)
            evidence = item['evidence']
            if not isinstance(evidence, dict) or set(evidence) - set(EVIDENCE):
                raise ValueError('Use the supported job evidence fields.')
            facts = {key: _text(value, EVIDENCE[key].lower(), 1200, multiline=True)
                     for key, value in evidence.items()}
            prepared.append((employer, title, url, json.dumps(facts, ensure_ascii=False)))
        niches = self._employment_niches()
        results = []
        with self.coordinator._database(write=True) as db:
            self._validated_account(db, account, niches)
            for employer, title, url, facts in prepared:
                existing = db.execute('SELECT id FROM job_applications WHERE search_account=? AND direct_url=?',
                                      (account, url)).fetchone()
                if existing:
                    results.append({'id': existing['id'], 'created': False})
                    continue
                ident = uuid4().hex
                db.execute('''INSERT INTO job_applications
                    (id,search_account,employer,title,direct_url,stage,evidence,updated_at)
                    VALUES (?,?,?,?,?,'discovered',?,?)''', (ident, account, employer, title, url, facts, _now()))
                self._event(db, ident, 'discovered', 'Research finding imported for review; claims are unverified.')
                results.append({'id': ident, 'created': True})
        return results

    def list(self, account):
        self._require_private()
        with self.coordinator._database() as db:
            self._account(db, account)
            return [dict(row) for row in db.execute("""SELECT id,employer,title,stage FROM job_applications
                                WHERE search_account=? ORDER BY updated_at DESC,rowid DESC""", (account,))]

    def get(self, account, ident):
        self._require_private()
        with self.coordinator._database() as db:
            row = dict(self._entry(db, account, ident))
            row['evidence'] = json.loads(row['evidence'])
            row['history'] = [dict(event) for event in db.execute(
                'SELECT stage,detail,occurred FROM job_application_events WHERE application=? ORDER BY rowid', (ident,))]
            linked = db.execute('SELECT account_id FROM job_employment_accounts WHERE application=?',
                                (ident,)).fetchone()
            row['employment_account'] = linked['account_id'] if linked else None
        return row

    def verify(self, account, ident, *, revision, evidence, confirmed):
        self._require_private()
        if type(confirmed) is not bool or not confirmed:
            raise ValueError('Confirm the employer, current opening, and application route before recording verification.')
        if not isinstance(evidence, dict) or evidence.keys() != EVIDENCE.keys():
            raise ValueError('Review every evidence field, including unresolved information.')
        details = {key: _text(evidence[key], label.lower(), 1200, multiline=True)
                   for key, label in EVIDENCE.items()}
        with self.coordinator._database(write=True) as db:
            row = self._entry(db, account, ident, revision)
            stage = 'verified' if row['stage'] == 'discovered' else row['stage']
            if row['stage'] not in {'discovered', 'verified', 'prepared'}:
                raise ValueError('Record later developments in the application status history.')
            if row['stage'] == 'prepared':
                stage = 'verified'
            db.execute("""UPDATE job_applications SET stage=?,evidence=?,revision=revision+1,updated_at=?
                          WHERE id=?""", (stage, json.dumps(details, ensure_ascii=False), _now(), ident))
            self._event(db, ident, stage, 'Opening and evidence reviewed by the owner.')

    def move(self, account, ident, *, revision, stage, detail):
        self._require_private()
        detail = _text(detail, 'an observed status update or confirmation', 2000, multiline=True)
        with self.coordinator._database(write=True) as db:
            row = self._entry(db, account, ident, revision)
            if stage not in TRANSITIONS[row['stage']]:
                raise ValueError('Choose a status available from the current application stage.')
            if stage == 'discovered':
                db.execute("UPDATE job_applications SET evidence='{}' WHERE id=?", (ident,))
            db.execute('UPDATE job_applications SET stage=?,revision=revision+1,updated_at=? WHERE id=?',
                       (stage, _now(), ident))
            self._event(db, ident, stage, detail)

    def create_employment(self, account, ident, *, revision, title, purpose):
        self._require_private()
        title = _text(title, 'an employment account name', 180)
        purpose = _text(purpose, 'the accepted responsibilities', 10_000, multiline=True)
        with self.coordinator._database(write=True) as db:
            row = self._entry(db, account, ident, revision)
            if row['stage'] != 'accepted':
                raise ValueError('Record the accepted employment agreement first.')
            linked = db.execute('SELECT account_id FROM job_employment_accounts WHERE application=?',
                                (ident,)).fetchone()
            if linked:
                return linked['account_id']
            search = self._account(db, account)
            employment = 'account-' + uuid4().hex
            db.execute("""INSERT INTO income_accounts(id,niche_id,title,purpose,status,platforms,created_at)
                          VALUES (?,?,?,?,'active','[]',?)""",
                       (employment, search['niche_id'], title, purpose, _now()))
            db.execute('INSERT INTO job_employment_accounts VALUES (?,?)', (ident, employment))
            self._event(db, ident, 'accepted', 'The owner created a linked employment account.')
            return employment

    def files(self, account, ident):
        from .runner import _ensure_private_dir

        entry = self.get(account, ident)
        root = self.coordinator.db_path.parent
        return _ensure_private_dir(root / 'job-application-work' / entry['id'], root)
