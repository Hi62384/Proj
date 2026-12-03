"""Finite account work with a stable local identity and private notes."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
import re
from uuid import uuid4


STATES = {'planned': 'Planned', 'working': 'Working', 'review': 'Review', 'complete': 'Complete'}


def private_project_id(selection):
    if isinstance(selection, str) and re.fullmatch(r'private-project:[0-9a-f]{32}', selection):
        return selection.split(':', 1)[1]
    return None


def _title(value):
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > 180
            or any(ord(char) < 32 for char in value)):
        raise ValueError('Enter a project title of up to 180 characters on one line.')
    return value.strip()


def _due(value):
    if not value:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('Enter a due date in YYYY-MM-DD format.')
    return date.fromisoformat(value).isoformat()


def _version(assignment):
    payload = [assignment['latest_message'], assignment['title'], assignment['due_date']]
    return sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


class PrivateProjects:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.available = not coordinator.db_path.is_relative_to(coordinator.repo)
        if self.available:
            with coordinator._database(write=True) as db:
                legacy = any(row['name'] == 'thread_key' and row['notnull']
                             for row in db.execute('PRAGMA table_info(private_account_projects)'))
                if legacy:
                    db.execute('ALTER TABLE private_account_projects RENAME TO mailbox_project_migration')
                db.execute("""CREATE TABLE IF NOT EXISTS private_account_projects (
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES income_accounts(id), thread_key TEXT,
                    title TEXT NOT NULL, due_date TEXT, state TEXT NOT NULL, notes TEXT NOT NULL,
                    source_version TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(account_id,thread_key),
                    FOREIGN KEY(account_id,thread_key) REFERENCES income_assignments(account_id,thread_key)
                )""")
                if legacy:
                    db.execute('INSERT INTO private_account_projects SELECT * FROM mailbox_project_migration')
                    db.execute('DROP TABLE mailbox_project_migration')
                columns = {row['name'] for row in db.execute('PRAGMA table_info(private_account_projects)')}
                if 'parent_id' not in columns:
                    db.execute('ALTER TABLE private_account_projects ADD COLUMN parent_id TEXT')
                if 'progress_percent' not in columns:
                    db.execute('ALTER TABLE private_account_projects ADD COLUMN progress_percent INTEGER')
                if 'platform_tags' not in columns:
                    db.execute("ALTER TABLE private_account_projects ADD COLUMN platform_tags TEXT NOT NULL DEFAULT '[]'")
                if 'continues_after_parent' not in columns:
                    db.execute('ALTER TABLE private_account_projects ADD COLUMN continues_after_parent INTEGER NOT NULL DEFAULT 0')
                if 'deadline_source' not in columns:
                    db.execute("ALTER TABLE private_account_projects ADD COLUMN deadline_source TEXT NOT NULL DEFAULT 'recorded'")
                if 'deadline_timezone' not in columns:
                    db.execute("ALTER TABLE private_account_projects ADD COLUMN deadline_timezone TEXT NOT NULL DEFAULT 'UTC'")
                # A missing employer deadline is not a reason to leave finite work
                # unscheduled. Mark this explicitly as our planning deadline.
                if db.execute("SELECT 1 FROM private_account_projects WHERE due_date IS NULL AND state!='complete'").fetchone():
                    db.execute("""UPDATE private_account_projects SET due_date=?,deadline_source='planning',
                                  revision=revision+1 WHERE due_date IS NULL AND state!='complete'""",
                               (self._planning_due(),))
                # Preserve previously completed private work before hiding it from active navigation.
                timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
                for row in db.execute("SELECT * FROM private_account_projects WHERE state='complete'").fetchall():
                    payload = {'id': row['id'], 'title': row['title'], 'due_date': row['due_date'],
                               'notes': row['notes'], 'source_version': row['source_version'],
                               'thread_key': row['thread_key'], 'revision': row['revision'],
                               'completed_at': timestamp, 'completion_time_known': False}
                    db.execute('INSERT OR IGNORE INTO income_account_history VALUES (?, ?, ?, ?, ?)',
                               (row['account_id'], f"private-completed:{row['id']}:{row['revision']}",
                                'private_project_completed', json.dumps(payload, ensure_ascii=False, sort_keys=True), timestamp))

    def _planning_due(self):
        try:
            value = (self.coordinator.repo / 'business_portfolio/.research_prompt_days').read_text(encoding='utf-8').strip()
            days = int(value) if re.fullmatch(r'[1-9][0-9]{0,5}', value) else 21
        except (OSError, UnicodeError):
            days = 21
        try:
            return (datetime.now(timezone.utc).date() + timedelta(days=days)).isoformat()
        except OverflowError as error:
            raise ValueError('The configured project day limit produces an invalid deadline.') from error

    def _insert(self, db, account, thread_key, title, due, version):
        due = _due(due)
        source = ('assignment' if thread_key else 'owner') if due else 'planning'
        due = due or self._planning_due()
        ident = uuid4().hex
        db.execute("""INSERT INTO private_account_projects
                      (id,account_id,thread_key,title,due_date,state,notes,source_version,deadline_source)
                      VALUES (?,?,?,?,?,'planned','',?,?)""", (ident, account, thread_key, title, due, version, source))
        return ident

    def _require_private_storage(self):
        if not self.available:
            raise ValueError('Private projects require controller state outside the checkout.')

    @staticmethod
    def _source(db, account, thread_key):
        row = db.execute('SELECT * FROM income_assignments WHERE account_id=? AND thread_key=?',
                         (account, thread_key)).fetchone()
        if not row:
            raise ValueError('Save the mailbox assignment before creating a private project.')
        return row

    def proposal(self, account, message):
        self._require_private_storage()
        with self.coordinator._database() as db:
            row = db.execute('SELECT thread_key FROM income_messages WHERE account_id=? AND id=?',
                             (account, message)).fetchone()
            if not row:
                raise ValueError('The selected message is unavailable.')
            source = self._source(db, account, row['thread_key'])
            linked = db.execute('SELECT id FROM private_account_projects WHERE account_id=? AND thread_key=?',
                                (account, row['thread_key'])).fetchone()
            return {'thread_key': row['thread_key'], 'title': source['title'], 'due_date': source['due_date'],
                    'version': _version(source), 'project_id': linked['id'] if linked else None}

    def create(self, account, thread_key, *, expected, title):
        self._require_private_storage()
        title = _title(title)
        with self.coordinator._database(write=True) as db:
            source = self._source(db, account, thread_key)
            if _version(source) != expected:
                raise ValueError('The assignment changed. Review its latest version and retry.')
            linked = db.execute('SELECT id FROM private_account_projects WHERE account_id=? AND thread_key=?',
                                (account, thread_key)).fetchone()
            if linked:
                return linked['id']
            return self._insert(db, account, thread_key, title, source['due_date'], expected)

    def list(self):
        if not self.available:
            return []
        with self.coordinator._database() as db:
            return [dict(row, platform_tags=json.loads(row['platform_tags'])) for row in db.execute("""
                SELECT id, account_id, title, due_date, deadline_source, deadline_timezone,
                       state, parent_id, progress_percent, platform_tags
                FROM private_account_projects ORDER BY title COLLATE NOCASE,id""")]

    def create_child(self, parent_id, title, *, due, notes=''):
        self._require_private_storage()
        title, due = _title(title), _due(due)
        if not due or not isinstance(notes, str) or len(notes) > 20_000:
            raise ValueError('Provide a deadline and up to 20,000 characters of initial instructions.')
        with self.coordinator._database(write=True) as db:
            parent = db.execute("SELECT account_id FROM private_account_projects WHERE id=? AND state!='complete'",
                                (parent_id,)).fetchone()
            if not parent:
                raise ValueError('Select an active private parent project.')
            ident = self._insert(db, parent['account_id'], None, title, due, 'owner-created')
            db.execute('UPDATE private_account_projects SET parent_id=?,notes=? WHERE id=?',
                       (parent_id, notes, ident))
        return ident

    def get(self, ident):
        self._require_private_storage()
        with self.coordinator._database() as db:
            row = db.execute('SELECT * FROM private_account_projects WHERE id=?', (ident,)).fetchone()
            if not row:
                raise ValueError('The private project is unavailable.')
            if row['thread_key'] is None:
                delivery = db.execute('SELECT * FROM contract_deliveries WHERE project_id=?', (ident,)).fetchone()
                return {**dict(row), 'platform_tags': json.loads(row['platform_tags']),
                        'delivery': dict(delivery) if delivery else None,
                        'latest_version': row['source_version']}
            source = self._source(db, row['account_id'], row['thread_key'])
            return {**dict(row), 'platform_tags': json.loads(row['platform_tags']),
                    'latest_title': source['title'], 'latest_due': source['due_date'],
                    'latest_version': _version(source)}

    def work_folder(self, ident):
        return self._reconcile_files(ident, create=True)

    def _reconcile_files(self, ident, *, create=False):
        """Move only the project folder; current DB state is the recovery journal."""
        from .runner import _ensure_private_dir, _ordinary_directory
        self._require_private_storage()
        if not isinstance(ident, str) or not re.fullmatch('[a-f0-9]{32}', ident):
            raise ValueError('Invalid private project identity.')
        root = self.coordinator.db_path.parent
        active = _ensure_private_dir(root / 'private-project-work', root) / ident
        retained = _ensure_private_dir(root / 'private-project-recovery', root) / ident
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT state FROM private_account_projects WHERE id=?', (ident,)).fetchone()
            if not row:
                raise ValueError('The private project is unavailable.')
            for folder in (active, retained):
                if (folder.exists() or folder.is_symlink()) and not _ordinary_directory(folder):
                    raise ValueError('A private project folder is linked or unavailable.')
            if active.exists() and retained.exists():
                raise ValueError('Both active and retained project folders exist. Review them before continuing.')
            desired, previous = (retained, active) if row['state'] == 'complete' else (active, retained)
            if previous.exists():
                if self._active_draft(db, ident):
                    return previous
                os.rename(previous, desired)
            if create and not desired.exists():
                desired = _ensure_private_dir(desired, root)
            return desired

    @staticmethod
    def _active_draft(db, ident):
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='private_draft_jobs'").fetchone()
        return bool(exists and db.execute("SELECT 1 FROM private_draft_jobs WHERE project_id=? AND status IN ('queued','running')",
                                          (ident,)).fetchone())

    def recover_files(self):
        """Retry interrupted moves using current project state without replacing files."""
        if not self.available:
            return
        with self.coordinator._database() as db:
            identities = [row['id'] for row in db.execute('SELECT id FROM private_account_projects')]
        for ident in identities:
            try:
                self._reconcile_files(ident)
            except (OSError, ValueError):
                pass  # The account remains available; opening its files reports the problem.

    def save(self, ident, *, revision, title, due, state, notes, accept_assignment=None, progress=None, platforms=None,
             continues_after_parent=None):
        self._require_private_storage()
        title, due = _title(title), _due(due)
        if state not in STATES or not isinstance(notes, str) or len(notes) > 20_000:
            raise ValueError('Choose a project status and use up to 20,000 characters for private notes.')
        if state == 'complete' and not notes.strip():
            raise ValueError('Save the result and its evidence in private notes before completing the project.')
        if progress is not None and (type(progress) is not int or not -1 <= progress <= 99):
            raise ValueError('Use a progress estimate between 0 and 99, or leave it unknown.')
        from .accounts import normalize_platform_tags
        tags = json.dumps(normalize_platform_tags(platforms)) if platforms is not None else None
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT * FROM private_account_projects WHERE id=?', (ident,)).fetchone()
            if not row or row['revision'] != revision:
                raise ValueError('The project changed. Reload it before saving.')
            if (state == 'complete') != (row['state'] == 'complete') and self._active_draft(db, ident):
                raise ValueError('Stop the private draft and wait for it to finish before changing completion status.')
            if row['thread_key'] is None and state == 'complete' and row['source_version'] != 'owner-created':
                accepted = db.execute("""SELECT 1 FROM contract_deliveries
                                         WHERE project_id=? AND acceptance!=''""", (ident,)).fetchone()
                if not accepted:
                    raise ValueError('Record reviewed customer acceptance before completing delivery.')
            version = row['source_version']
            deadline_source = row['deadline_source'] if due == row['due_date'] else 'owner'
            if accept_assignment is not None:
                source = self._source(db, row['account_id'], row['thread_key'])
                if _version(source) != accept_assignment:
                    raise ValueError('The assignment changed again. Review the new version before saving.')
                version = accept_assignment
                due = source['due_date'] or due or row['due_date'] or self._planning_due()
                deadline_source = 'assignment' if source['due_date'] else 'planning'
            if not due:
                raise ValueError('Every private project needs a planning due date; it cannot be cleared.')
            estimate = row['progress_percent'] if progress is None else (None if progress == -1 else progress)
            tags = row['platform_tags'] if tags is None else tags
            continuing = row['continues_after_parent'] if continues_after_parent is None else bool(continues_after_parent)
            continuing = int(bool(row['parent_id'] and continuing))
            db.execute("""UPDATE private_account_projects SET title=?,due_date=?,deadline_source=?,state=?,notes=?,progress_percent=?,
                          platform_tags=?,continues_after_parent=?,
                          source_version=?,revision=revision+1 WHERE id=?""",
                       (title, due, deadline_source, state, notes, estimate, tags, continuing, version, ident))
            if row['state'] == 'complete' and state != 'complete' and row['parent_id']:
                if not db.execute("SELECT 1 FROM private_account_projects WHERE id=? AND state!='complete'",
                                  (row['parent_id'],)).fetchone():
                    db.execute('UPDATE private_account_projects SET parent_id=NULL,continues_after_parent=0 WHERE id=?',
                               (ident,))
            if state == 'complete':
                if db.execute("""SELECT 1 FROM private_account_projects WHERE parent_id=?
                                 AND state!='complete' AND continues_after_parent=0""",
                              (ident,)).fetchone():
                    raise ValueError('Finish active subprojects before completing this project.')
                destination = row['parent_id'] or row['account_id']
                relocations = [{'id': child['id'], 'from': ident, 'to': destination}
                               for child in db.execute('SELECT id FROM income_accounts WHERE parent_id=?', (ident,))]
                db.execute('UPDATE income_accounts SET parent_id=? WHERE parent_id=?', (destination, ident))
                project_moves = [{'id': child['id'], 'from': ident, 'to': destination}
                                 for child in db.execute("""SELECT id FROM private_account_projects
                                     WHERE parent_id=? AND state!='complete'""", (ident,))]
                db.execute("""UPDATE private_account_projects SET parent_id=?,continues_after_parent=0,
                              revision=revision+1 WHERE parent_id=? AND state!='complete'""",
                           (row['parent_id'], ident))
                timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
                payload = {'id': ident, 'title': title, 'due_date': due, 'notes': notes,
                           'deadline_source': deadline_source, 'deadline_timezone': row['deadline_timezone'],
                           'source_version': version, 'thread_key': row['thread_key'],
                           'parent_project': row['parent_id'], 'franchise_relocations': relocations,
                           'platform_tags': json.loads(tags),
                           'project_relocations': project_moves,
                           'revision': revision + 1, 'completed_at': timestamp}
                payload['completed_children'] = [dict(child) for child in db.execute(
                    """SELECT id,title,revision FROM private_account_projects
                       WHERE parent_id=? AND state='complete' ORDER BY id""", (ident,))]
                db.execute('INSERT INTO income_account_history VALUES (?, ?, ?, ?, ?)',
                           (row['account_id'], f'private-completed:{ident}:{revision + 1}',
                            'private_project_completed', json.dumps(payload, ensure_ascii=False, sort_keys=True), timestamp))
        try:
            folder = self._reconcile_files(ident)
            pending = folder.parent.name != ('private-project-recovery' if state == 'complete' else 'private-project-work')
        except (OSError, ValueError):
            pending = True
        return {'files_pending': pending}
