"""Local ongoing account records and append-only account history."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from uuid import uuid4

ACCOUNT_STATUSES = ('planning', 'active', 'paused', 'discontinued')


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def private_hierarchy_records(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='private_account_projects'").fetchone():
        return []
    columns = {row['name'] for row in db.execute('PRAGMA table_info(private_account_projects)')}
    parent = 'COALESCE(p.parent_id,p.account_id)' if 'parent_id' in columns else 'p.account_id'
    return [dict(row) for row in db.execute(f"""SELECT p.id, a.niche_id, p.state,
        {parent} AS parent_id FROM private_account_projects p
        JOIN income_accounts a ON p.account_id=a.id WHERE p.state!='complete'""")]


def normalize_platform_tags(platforms):
    tags = {}
    if not isinstance(platforms, (list, tuple)) or not all(isinstance(tag, str) for tag in platforms):
        raise ValueError('Provide platform tags as a list of names.')
    for tag in platforms:
        tag = tag.strip()
        if not tag or len(tag) > 80 or any(ord(char) < 32 for char in tag):
            raise ValueError('Platform names must be 1–80 characters on one line.')
        tags.setdefault(tag.casefold(), tag)
    if len(tags) > 40:
        raise ValueError('Use at most 40 platform tags.')
    return list(tags.values())


class Accounts:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        with coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS income_accounts (
                id TEXT PRIMARY KEY, niche_id TEXT NOT NULL, title TEXT NOT NULL,
                purpose TEXT NOT NULL, status TEXT NOT NULL, platforms TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""")
            if 'parent_id' not in {row['name'] for row in db.execute('PRAGMA table_info(income_accounts)')}:
                db.execute('ALTER TABLE income_accounts ADD COLUMN parent_id TEXT')
            db.execute("""CREATE TABLE IF NOT EXISTS income_account_history (
                account_id TEXT NOT NULL REFERENCES income_accounts(id),
                event_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                created_at TEXT NOT NULL, PRIMARY KEY (account_id, event_id)
            )""")

    def create(self, niche_id, title, purpose='', platforms=(), *, reuse_existing=False, parent_id=None):
        if not isinstance(niche_id, str) or not niche_id.strip():
            raise ValueError('Select an active niche for this account.')
        if not isinstance(title, str):
            raise ValueError('Enter an account name.')
        title = title.strip()
        if not title or len(title) > 180 or any(ord(char) < 32 for char in title):
            raise ValueError('Enter an account name of up to 180 characters on one line.')
        if not isinstance(purpose, str) or len(purpose) > 10_000:
            raise ValueError('Enter an account purpose of up to 10,000 characters.')
        tags = normalize_platform_tags(platforms)
        ident = 'account-' + uuid4().hex
        from .project_management import _single_writer
        # Root franchises must participate in the same catalog writer lock as
        # niche deletion, otherwise a stale selection can create an orphan.
        with _single_writer(self.coordinator.repo / 'business_portfolio'), self.coordinator._database(write=True) as db:
            projects, niches = self.coordinator._catalog()
            if not any(niche['id'] == niche_id for niche in niches):
                raise ValueError('Select an active niche for this franchise.')
            if parent_id is not None:
                from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy
                from business_portfolio.tools.project_workflow import phase_of
                if parent_id in projects and phase_of(projects[parent_id]) == 'complete':
                    raise ValueError('Select an active parent project.')
                if parent_id in projects:
                    journal = (self.coordinator.repo / 'business_portfolio/.local/account_completions'
                               / parent_id / 'completion.json')
                    if journal.exists():
                        raise ValueError('Resume the parent project completion before adding a subfranchise.')
                franchises = [dict(row) for row in db.execute('SELECT id, niche_id, parent_id FROM income_accounts')]
                franchises.append(dict(id=ident, niche_id=niche_id, parent_id=parent_id))
                FranchiseHierarchy([*projects.values(), *private_hierarchy_records(db)], franchises)
            if reuse_existing:
                matches = [row['id'] for row in db.execute(
                    'SELECT id, title FROM income_accounts WHERE niche_id=? AND parent_id IS ?', (niche_id, parent_id))
                    if row['title'].casefold() == title.casefold()]
                if len(matches) > 1:
                    raise ValueError('More than one existing account matches this discovery.')
                if matches:
                    return matches[0]
            db.execute("""INSERT INTO income_accounts
                       (id,niche_id,title,purpose,status,platforms,created_at,parent_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                       (ident, niche_id, title, purpose, 'planning', json.dumps(tags), _now(), parent_id))
        return ident

    def private_hierarchy_records(self):
        with self.coordinator._database() as db:
            return private_hierarchy_records(db)

    def list(self, niche_id=None):
        with self.coordinator._database() as db:
            query = 'SELECT * FROM income_accounts'
            args = ()
            if niche_id is not None:
                query += ' WHERE niche_id=?'
                args = (niche_id,)
            return [dict(row, platforms=json.loads(row['platforms'])) for row in db.execute(
                query + ' ORDER BY title COLLATE NOCASE, id', args)]

    def get(self, ident):
        with self.coordinator._database() as db:
            row = db.execute('SELECT * FROM income_accounts WHERE id=?', (ident,)).fetchone()
            return dict(row, platforms=json.loads(row['platforms'])) if row else None

    def move(self, ident, parent_id, *, expected_parent):
        """Change structural placement without transferring franchise-owned data."""
        from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy
        from business_portfolio.tools.project_workflow import phase_of
        from .project_management import _single_writer

        portfolio = self.coordinator.repo / 'business_portfolio'
        with _single_writer(portfolio), self.coordinator._database(write=True) as db:
            franchises = {row['id']: dict(row) for row in db.execute(
                'SELECT id, niche_id, parent_id FROM income_accounts')}
            record = franchises.get(ident)
            if record is None or record['parent_id'] != expected_parent:
                raise ValueError('The franchise parent changed. Reload before moving it.')
            if parent_id == expected_parent:
                return False
            projects = self.coordinator._catalog()[0]
            if parent_id in projects and (phase_of(projects[parent_id]) == 'complete' or
                    (portfolio / '.local/account_completions' / parent_id / 'completion.json').exists()):
                raise ValueError('Select an active project with no pending completion.')
            record['parent_id'] = parent_id
            FranchiseHierarchy([*projects.values(), *private_hierarchy_records(db)], franchises.values())
            db.execute('UPDATE income_accounts SET parent_id=? WHERE id=?', (parent_id, ident))
            payload = json.dumps({'from': expected_parent, 'to': parent_id})
            db.execute('INSERT INTO income_account_history VALUES (?, ?, ?, ?, ?)',
                       (ident, 'move:' + uuid4().hex, 'franchise_relocated', payload, _now()))
        return True

    def rename(self, ident, title, *, expected):
        from .project_management import _title
        title = _title(title)
        with self.coordinator._database(write=True) as db:
            changed = db.execute('UPDATE income_accounts SET title=? WHERE id=? AND title=?',
                                 (title, ident, expected))
            if changed.rowcount != 1:
                raise ValueError('The franchise changed. Reload before renaming.')

    def update_platforms(self, ident, tags, *, expected):
        new = normalize_platform_tags(tags)
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT platforms FROM income_accounts WHERE id=?', (ident,)).fetchone()
            if row is None or json.loads(row['platforms']) != expected:
                raise ValueError('The account platform tags changed. Reopen the editor and try again.')
            db.execute('UPDATE income_accounts SET platforms=? WHERE id=?', (json.dumps(new), ident))

    def update_status(self, ident, status, *, expected):
        """Change an account's local operating state with an auditable history event."""
        if status not in ACCOUNT_STATUSES:
            raise ValueError('Choose planning, active, paused, or discontinued.')
        if expected not in ACCOUNT_STATUSES:
            raise ValueError('The account status changed. Reopen the account and try again.')
        if status == expected:
            return False
        event = {'previous_status': expected, 'status': status, 'changed_at': _now()}
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT status FROM income_accounts WHERE id=?', (ident,)).fetchone()
            if row is None or row['status'] != expected:
                raise ValueError('The account status changed. Reopen the account and try again.')
            db.execute('UPDATE income_accounts SET status=? WHERE id=? AND status=?', (status, ident, expected))
            db.execute('INSERT INTO income_account_history VALUES (?, ?, ?, ?, ?)',
                       (ident, 'status:' + uuid4().hex, 'status_changed', json.dumps(event, sort_keys=True), _now()))
        return True

    def completed_projects(self, ident):
        with self.coordinator._database() as db:
            return [json.loads(row['payload']) for row in db.execute(
                """SELECT payload FROM income_account_history
                   WHERE account_id=? AND kind='project_completed'
                   ORDER BY created_at DESC, event_id""", (ident,))]

    def history_revision(self, ident):
        """Cheap change marker for append-only retained history across windows."""
        with self.coordinator._database() as db:
            row = db.execute('''SELECT COUNT(*) AS count, MAX(rowid) AS latest
                                FROM income_account_history WHERE account_id=?''', (ident,)).fetchone()
            return row['count'], row['latest']

    def project_child_outcomes(self, parent_id):
        with self.coordinator._database() as db:
            return [json.loads(row['payload']) for row in db.execute("""
                SELECT payload FROM income_account_history
                WHERE kind='project_completed' AND json_valid(payload)
                  AND json_extract(payload, '$.parent_project')=?
                ORDER BY created_at DESC, event_id""", (parent_id,))]

    def status_history(self, ident):
        with self.coordinator._database() as db:
            return [dict(json.loads(row['payload']), event_id=row['event_id']) for row in db.execute(
                """SELECT event_id,payload FROM income_account_history
                   WHERE account_id=? AND kind='status_changed'
                   ORDER BY created_at DESC,event_id LIMIT 100""", (ident,))]

    def completed_private_projects(self, ident):
        """Return the latest retained completion for private projects still complete."""
        with self.coordinator._database() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='private_account_projects'").fetchone():
                return []
            return [json.loads(row['payload']) for row in db.execute('''SELECT h.payload
                FROM income_account_history h JOIN private_account_projects p
                  ON p.account_id=h.account_id AND p.id=CASE WHEN json_valid(h.payload)
                     THEN json_extract(h.payload, '$.id') ELSE NULL END
                WHERE h.account_id=? AND h.kind='private_project_completed' AND json_valid(h.payload)
                  AND p.state='complete' AND CASE WHEN json_valid(h.payload)
                      THEN json_extract(h.payload, '$.revision') ELSE NULL END=p.revision
                ORDER BY h.created_at DESC, h.event_id''', (ident,))]

    def completion_revision(self):
        with self.coordinator._database() as db:
            row = db.execute("SELECT COUNT(*) AS count, MAX(rowid) AS latest FROM income_account_history WHERE kind='project_completed'").fetchone()
            return row['count'], row['latest']

    def completion_records(self):
        """Tree metadata only; do not expose full retained work to the UI poll."""
        with self.coordinator._database() as db:
            rows = db.execute("""SELECT account_id, payload FROM income_account_history
                WHERE kind='project_completed' AND json_valid(payload) ORDER BY created_at DESC,event_id""")
            result, seen = [], set()
            for row in rows:
                record = json.loads(row['payload'])
                ident = record.get('id')
                if ident in seen or not isinstance(ident, str):
                    continue
                seen.add(ident)
                result.append(dict({key: record.get(key) for key in ('id', 'title', 'parent_id', 'parent_project',
                    'niche_id', 'niche_path', 'platforms_supported', 'platforms_proposed', 'platform_tags', 'due_date', 'completed_at')},
                    account_id=row['account_id']))
            return result

    def completion_record(self, account, project):
        with self.coordinator._database() as db:
            row = db.execute("""SELECT payload FROM income_account_history WHERE account_id=?
                AND kind='project_completed' AND json_valid(payload) AND json_extract(payload, '$.id')=?
                ORDER BY created_at DESC,event_id LIMIT 1""", (account, project)).fetchone()
            return json.loads(row['payload']) if row else None

    def all_completed_projects(self):
        """Load retained completions for active accounts in one database read."""
        with self.coordinator._database() as db:
            return [dict(row) for row in db.execute(
                """SELECT json_extract(history.payload, '$.id') AS id,
                          json_extract(history.payload, '$.parent_project') AS parent_project
                   FROM income_account_history AS history
                   JOIN income_accounts AS account ON account.id = history.account_id
                   WHERE history.kind='project_completed' AND json_valid(history.payload)
                   ORDER BY history.created_at DESC, history.event_id""")]

    def record_event(self, account_id, event_id, kind, data, *, relocations=()):
        """Replaying an identical event is safe; conflicting content is rejected."""
        payload = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        with self.coordinator._database(write=True) as db:
            existing = db.execute(
                'SELECT kind, payload FROM income_account_history WHERE account_id=? AND event_id=?',
                (account_id, event_id)).fetchone()
            if existing:
                if (existing['kind'], existing['payload']) != (kind, payload):
                    raise ValueError('This account event ID already has different content.')
                return False
            for relocation in relocations:
                changed = db.execute('UPDATE income_accounts SET parent_id=? WHERE id=? AND parent_id=?',
                                     (relocation['to'], relocation['id'], relocation['from']))
                if changed.rowcount != 1:
                    raise ValueError('A franchise parent changed during completion. Review the recovery journal.')
            db.execute('INSERT INTO income_account_history VALUES (?, ?, ?, ?, ?)',
                       (account_id, event_id, kind, payload, _now()))
            return True
