"""Account-owned production history, publication evidence, and observed analytics."""
from datetime import date
import json
import re
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from business_portfolio.tools.income_models import CONTENT, income_model
from business_portfolio.tools.project_ownership import account_owner
from .applications import _now, _text
from .project_lifecycle import _url


CONTENT_PATH = 'audience-and-content'
METRICS = {'views': 'Views', 'impressions': 'Impressions', 'interactions': 'Interactions',
           'watch_minutes': 'Watch minutes', 'clicks': 'Clicks', 'follows': 'Attributed follows'}
MONETIZATION = {'unknown': 'Unverified', 'ineligible': 'Ineligible', 'eligible': 'Eligible',
                'pending': 'Application pending', 'active': 'Active', 'suspended': 'Suspended'}


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('Enter an observed date in YYYY-MM-DD format.')
    parsed = date.fromisoformat(value)
    if parsed > date.today():
        raise ValueError('Enter a date on or before today for observed results.')
    return parsed.isoformat()


def _publication_url(value):
    source = _url(_text(value, 'a direct public link', 2048))
    parsed = urlsplit(source)
    if '\\' in value:
        raise ValueError('Enter the direct public link.')
    host = parsed.hostname
    if ':' in host:
        host = '[' + host + ']'
    port = parsed.port
    default = 443 if parsed.scheme == 'https' else 80
    authority = host + (f':{port}' if port not in {None, default} else '')
    return urlunsplit((parsed.scheme, authority, parsed.path or '/', parsed.query, ''))


class ContentHistory:
    def __init__(self, accounts):
        self.accounts = accounts
        self.coordinator = accounts.coordinator
        self.available = not self.coordinator.db_path.is_relative_to(self.coordinator.repo)
        if self.available:
            with self.coordinator._database(write=True) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS channel_content (
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES income_accounts(id),
                    title TEXT NOT NULL, method TEXT NOT NULL, source_ref TEXT NOT NULL,
                    project_id TEXT, revision INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS channel_publications (
                    id TEXT PRIMARY KEY, content_id TEXT NOT NULL REFERENCES channel_content(id),
                    platform TEXT NOT NULL, platform_key TEXT NOT NULL, url TEXT NOT NULL,
                    published_on TEXT NOT NULL, evidence TEXT NOT NULL, verified_at TEXT NOT NULL,
                    provenance TEXT NOT NULL
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS channel_observations (
                    publication_id TEXT NOT NULL REFERENCES channel_publications(id),
                    observed_on TEXT NOT NULL, metrics TEXT NOT NULL, evidence TEXT NOT NULL,
                    PRIMARY KEY(publication_id,observed_on)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS channel_monetization (
                    account_id TEXT NOT NULL REFERENCES income_accounts(id), platform TEXT NOT NULL,
                    platform_key TEXT NOT NULL, status TEXT NOT NULL, observed_on TEXT NOT NULL,
                    evidence TEXT NOT NULL, PRIMARY KEY(account_id,platform_key,observed_on)
                )""")

    def _require(self):
        if not self.available:
            raise ValueError('Content history requires private controller state outside the checkout.')

    def supports(self, account):
        if not self.available:
            return False
        owner = self.accounts.get(account)
        if not owner:
            return False
        _, niches = self.coordinator._catalog()
        return any(row['id'] == owner['niche_id'] and
                   (row['path'] == CONTENT_PATH or row['path'].startswith(CONTENT_PATH + '/')) for row in niches)

    def _check_account(self, account):
        self._require()
        if not self.supports(account):
            raise ValueError('Choose an account in Audience & Content.')

    def receipts(self, account):
        self._check_account(account)
        return [row for row in self.accounts.completed_projects(account)
                if row.get('income_model') == CONTENT and
                (row.get('sale_links') or row.get('other_links')) and row.get('outcome_evidence')]

    def _project(self, account, ident):
        if not ident:
            return None
        projects, _ = self.coordinator._catalog()
        row = projects.get(ident)
        if row and income_model(row) == CONTENT and account_owner(row, projects) == account:
            return ident
        if any(row['id'] == ident for row in self.receipts(account)):
            return ident
        raise ValueError('Link a content project or completed receipt owned by this account.')

    @staticmethod
    def _piece(db, account, ident):
        row = db.execute('SELECT * FROM channel_content WHERE id=? AND account_id=?', (ident, account)).fetchone()
        if not row:
            raise ValueError('This content entry is unavailable in the selected account.')
        return row

    def save_piece(self, account, *, title, method, source, project_id='', ident=None, revision=None):
        self._check_account(account)
        title = _text(title, 'a content title', 180)
        method = _text(method, 'the planned or actual production method', 5000, multiline=True)
        source = _text(source, 'a script, source, or planning reference', 2000, multiline=True)
        project_id = self._project(account, project_id)
        with self.coordinator._database(write=True) as db:
            if ident:
                row = self._piece(db, account, ident)
                if row['revision'] != revision:
                    raise ValueError('This entry changed. Reload it before saving.')
                if row['project_id'] != project_id and db.execute(
                        "SELECT 1 FROM channel_publications WHERE content_id=? AND provenance='completion receipt'",
                        (ident,)).fetchone():
                    raise ValueError('Keep the project link used by this publication receipt.')
                db.execute("""UPDATE channel_content SET title=?,method=?,source_ref=?,project_id=?,revision=revision+1
                              WHERE id=?""", (title, method, source, project_id, ident))
            else:
                ident = uuid4().hex
                db.execute("""INSERT INTO channel_content(id,account_id,title,method,source_ref,project_id,created_at)
                              VALUES (?,?,?,?,?,?,?)""", (ident, account, title, method, source, project_id, _now()))
        return ident

    def publish(self, account, ident, *, platform, url, published_on, evidence, confirmed=False, receipt=False):
        self._check_account(account)
        platform = _text(platform, 'a publication platform', 80)
        url = _publication_url(url)
        published_on = _date(published_on)
        if not receipt and confirmed is not True:
            raise ValueError('Confirm you observed the published content at this URL.')
        evidence = _text(evidence, 'publication evidence', 2000, multiline=True)
        receipts = {row['id']: row for row in self.receipts(account)} if receipt else {}
        provenance = 'completion receipt' if receipt else 'owner observation'
        with self.coordinator._database(write=True) as db:
            piece = self._piece(db, account, ident)
            if receipt:
                record = receipts.get(piece['project_id'])
                if not record or url not in {_publication_url(link) for key in ('sale_links', 'other_links')
                                             for link in record.get(key, [])}:
                    raise ValueError('Select a public URL in the content entry’s linked completion receipt.')
            existing = db.execute("""SELECT p.* FROM channel_publications p JOIN channel_content c ON c.id=p.content_id
                                     WHERE c.account_id=? AND p.url=?""", (account, url)).fetchone()
            if existing:
                if existing['content_id'] == ident and (existing['platform_key'], existing['published_on']) == (
                        platform.casefold(), published_on):
                    return existing['id']
                raise ValueError('This public URL already belongs to a publication in the account.')
            key = uuid4().hex
            db.execute('INSERT INTO channel_publications VALUES (?,?,?,?,?,?,?,?,?)',
                       (key, ident, platform, platform.casefold(), url, published_on, evidence, _now(), provenance))
        return key

    def observe(self, account, publication, *, observed_on, metrics, evidence):
        self._require()
        observed_on = _date(observed_on)
        if (not isinstance(metrics, dict) or not metrics or not metrics.keys() <= METRICS.keys()
                or any(type(value) is not int or not 0 <= value <= 10**12 for value in metrics.values())):
            raise ValueError('Enter measured whole-number counters. Leave unavailable counters blank.')
        evidence = _text(evidence, 'the platform or export where the counters were observed', 1500, multiline=True)
        payload = json.dumps(metrics, sort_keys=True)
        with self.coordinator._database(write=True) as db:
            row = db.execute("""SELECT p.published_on FROM channel_publications p JOIN channel_content c ON c.id=p.content_id
                                WHERE p.id=? AND c.account_id=?""", (publication, account)).fetchone()
            if not row or observed_on < row['published_on']:
                raise ValueError('Choose a publication in this account and a date from its publication onward.')
            prior = db.execute('SELECT metrics,evidence FROM channel_observations WHERE publication_id=? AND observed_on=?',
                               (publication, observed_on)).fetchone()
            if prior and tuple(prior) != (payload, evidence):
                raise ValueError('An observation already exists for this publication and date.')
            if not prior:
                db.execute('INSERT INTO channel_observations VALUES (?,?,?,?)',
                           (publication, observed_on, payload, evidence))

    def monetization(self, account, *, platform, status, observed_on, evidence):
        self._check_account(account)
        platform = _text(platform, 'a monetization platform', 80)
        observed_on = _date(observed_on)
        if status not in MONETIZATION or status == 'unknown':
            raise ValueError('Choose a monetization status supported by the evidence.')
        evidence = _text(evidence, 'observed program eligibility or account status', 1500, multiline=True)
        with self.coordinator._database(write=True) as db:
            prior = db.execute("""SELECT status,evidence FROM channel_monetization WHERE account_id=?
                                  AND platform_key=? AND observed_on=?""",
                               (account, platform.casefold(), observed_on)).fetchone()
            if prior and tuple(prior) != (status, evidence):
                raise ValueError('A monetization status already exists for this platform and date.')
            if not prior:
                db.execute('INSERT INTO channel_monetization VALUES (?,?,?,?,?,?)',
                           (account, platform, platform.casefold(), status, observed_on, evidence))

    def entries(self, account):
        self._require()
        with self.coordinator._database() as db:
            pieces = [dict(row, publications=[]) for row in db.execute(
                'SELECT * FROM channel_content WHERE account_id=? ORDER BY rowid DESC', (account,))]
            by_id = {item['id']: item for item in pieces}
            for row in db.execute("""SELECT p.*,o.observed_on,o.metrics,o.evidence AS observation_evidence
                FROM channel_publications p JOIN channel_content c ON c.id=p.content_id
                LEFT JOIN channel_observations o ON o.publication_id=p.id AND o.observed_on=(
                    SELECT MAX(observed_on) FROM channel_observations WHERE publication_id=p.id)
                WHERE c.account_id=? ORDER BY p.published_on DESC,p.rowid DESC""", (account,)):
                by_id[row['content_id']]['publications'].append(dict(row, metrics=json.loads(row['metrics'] or '{}')))
            return pieces

    def summary(self, account):
        result = {}
        for piece in self.entries(account):
            for publication in piece['publications']:
                platform = result.setdefault(publication['platform_key'], dict(
                    label=publication['platform'], publications=0, metrics={}, observations={}, monetization=None))
                platform['publications'] += 1
                for key, value in publication['metrics'].items():
                    platform['metrics'][key] = platform['metrics'].get(key, 0) + value
                    platform['observations'][key] = platform['observations'].get(key, 0) + 1
        with self.coordinator._database() as db:
            for row in db.execute("""SELECT * FROM channel_monetization m WHERE account_id=? AND observed_on=(
                SELECT MAX(observed_on) FROM channel_monetization WHERE account_id=m.account_id
                AND platform_key=m.platform_key)""", (account,)):
                platform = result.setdefault(row['platform_key'], dict(
                    label=row['platform'], publications=0, metrics={}, observations={}, monetization=None))
                platform['monetization'] = dict(row)
        return sorted(result.values(), key=lambda item: item['label'].casefold())

    def observations(self, account, publication):
        self._require()
        with self.coordinator._database() as db:
            rows = db.execute("""SELECT o.observed_on,o.metrics,o.evidence FROM channel_observations o
                              JOIN channel_publications p ON p.id=o.publication_id
                              JOIN channel_content c ON c.id=p.content_id
                              WHERE o.publication_id=? AND c.account_id=? ORDER BY o.observed_on DESC""",
                              (publication, account))
            return [dict(row, metrics=json.loads(row['metrics'])) for row in rows]

    def progression(self, account):
        """Count publications with comparable observations and any recorded counter growth."""
        self._require()
        comparable = growing = 0
        with self.coordinator._database() as db:
            pairs = db.execute("""WITH ranked AS (
                    SELECT o.publication_id,o.metrics,ROW_NUMBER() OVER (
                        PARTITION BY o.publication_id ORDER BY o.observed_on DESC) AS position
                    FROM channel_observations o JOIN channel_publications p ON p.id=o.publication_id
                    JOIN channel_content c ON c.id=p.content_id WHERE c.account_id=?
                ) SELECT newer.metrics,older.metrics FROM ranked newer JOIN ranked older
                    ON newer.publication_id=older.publication_id
                    WHERE newer.position=1 AND older.position=2""", (account,))
            for current, prior in pairs:
                new, old = json.loads(current), json.loads(prior)
                shared = new.keys() & old.keys() & METRICS.keys()
                comparable += bool(shared)
                growing += any(new[name] > old[name] for name in shared)
        return comparable, growing
