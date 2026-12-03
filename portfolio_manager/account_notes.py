"""Private, revisioned account knowledge; revisions are never overwritten."""
from datetime import datetime, timezone
from uuid import uuid4

CATEGORIES = ('Strategy', 'Research', 'Lesson', 'Commitment', 'Opportunity', 'Priority', 'Link', 'Other')


class AccountNotes:
    def __init__(self, accounts):
        self.accounts = accounts
        self.coordinator = accounts.coordinator
        self.available = not self.coordinator.db_path.is_relative_to(self.coordinator.repo)
        if self.available:
            with self.coordinator._database(write=True) as db:
                db.execute('''CREATE TABLE IF NOT EXISTS account_note_versions (
                    account_id TEXT NOT NULL REFERENCES income_accounts(id), note_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, category TEXT NOT NULL, body TEXT NOT NULL,
                    status TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(account_id, note_id, revision))''')

    def _check(self, account):
        if not self.available:
            raise ValueError('Account notes require private controller storage outside the checkout.')
        if not self.accounts.get(account):
            raise ValueError('The selected account is unavailable.')

    def list(self, account):
        self._check(account)
        with self.coordinator._database() as db:
            return [dict(row) for row in db.execute('''SELECT n.* FROM account_note_versions n
                WHERE n.account_id=? AND n.revision=(SELECT MAX(v.revision) FROM account_note_versions v
                    WHERE v.account_id=n.account_id AND v.note_id=n.note_id)
                ORDER BY CASE n.status WHEN 'active' THEN 0 ELSE 1 END, n.updated_at DESC, n.note_id''', (account,))]

    def history(self, account, note):
        self._check(account)
        with self.coordinator._database() as db:
            return [dict(row) for row in db.execute('''SELECT * FROM account_note_versions
                WHERE account_id=? AND note_id=? ORDER BY revision DESC''', (account, note))]

    def save(self, account, *, category, body, status='active', note=None, expected=None):
        self._check(account)
        if category not in CATEGORIES or status not in {'active', 'resolved'}:
            raise ValueError('Choose a supported account note category and status.')
        if (not isinstance(body, str) or not body.strip() or len(body) > 10000
                or any(ord(char) < 32 and char not in '\n\r\t' for char in body)):
            raise ValueError('Enter a note of up to 10,000 characters.')
        if note is None:
            if expected is not None:
                raise ValueError('A new note cannot have a previous revision.')
            note, revision = uuid4().hex, 1
        else:
            if not isinstance(note, str) or type(expected) is not int or expected < 1:
                raise ValueError('Select an existing note and revision.')
            revision = expected + 1
        with self.coordinator._database(write=True) as db:
            previous = db.execute('''SELECT MAX(revision) FROM account_note_versions
                WHERE account_id=? AND note_id=?''', (account, note)).fetchone()[0]
            if previous != expected:
                raise ValueError('This note changed. Refresh it before saving.')
            db.execute('INSERT INTO account_note_versions VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (account, note, revision, category, body.strip(), status,
                        datetime.now(timezone.utc).isoformat(timespec='seconds')))
        return note
