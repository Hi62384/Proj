"""Persistent dispatch limits and one admission gate for managed AI turns."""
from collections import deque
from contextlib import contextmanager
from threading import Condition


class ResourceLimits:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.condition = Condition()
        self.active_ai = 0
        self.waiting_ai = deque()
        with coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS dispatch_limits (
                id INTEGER PRIMARY KEY CHECK(id=1), ai_turns INTEGER NOT NULL,
                browser_sessions INTEGER NOT NULL, reduced INTEGER NOT NULL
            )""")
            db.execute('''INSERT OR IGNORE INTO dispatch_limits (id,ai_turns,browser_sessions,reduced)
                          VALUES (1,4,2,0)''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(dispatch_limits)')}
            if 'graphical_sessions' not in columns:
                db.execute('ALTER TABLE dispatch_limits ADD COLUMN graphical_sessions INTEGER NOT NULL DEFAULT 1')
            self.settings = self._read(db)

    @staticmethod
    def _read(db):
        row = db.execute("""SELECT ai_turns, browser_sessions, graphical_sessions, reduced, max_workers
                            FROM dispatch_limits JOIN settings USING(id) WHERE id=1""").fetchone()
        return {**dict(row), 'reduced': bool(row['reduced'])}

    def snapshot(self):
        with self.condition:
            return {**self.settings, 'active_ai': self.active_ai,
                    'waiting_ai': len(self.waiting_ai),
                    'effective_ai_turns': self._effective('ai_turns'),
                    'effective_browsers': self._effective('browser_sessions'),
                    'effective_graphical': self._effective('graphical_sessions')}

    def update(self, *, ai_turns, browser_sessions, reduced, max_workers, graphical_sessions=None):
        for value, maximum, label in ((ai_turns, 32, 'AI turns'), (browser_sessions, 8, 'account browsers'),
                                      (max_workers, 32, 'project workers')):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f'Set {label} between 1 and {maximum}.')
        if type(reduced) is not bool:
            raise ValueError('Choose whether to reduce background activity.')
        if graphical_sessions is not None and (type(graphical_sessions) is not int or not 1 <= graphical_sessions <= 4):
            raise ValueError('Set graphical workers between 1 and 4.')
        with self.condition:
            with self.coordinator._database(write=True) as db:
                db.execute('UPDATE dispatch_limits SET ai_turns=?, browser_sessions=?, reduced=? WHERE id=1',
                           (ai_turns, browser_sessions, int(reduced)))
                db.execute('UPDATE settings SET max_workers=? WHERE id=1', (max_workers,))
                if graphical_sessions is not None:
                    db.execute('UPDATE dispatch_limits SET graphical_sessions=? WHERE id=1', (graphical_sessions,))
                settings = self._read(db)
            self.settings = settings
            self.condition.notify_all()

    def _effective(self, key):
        return 1 if self.settings['reduced'] else self.settings[key]

    @contextmanager
    def ai_slot(self, cancelled):
        ticket = object()
        with self.condition:
            self.waiting_ai.append(ticket)
            while not cancelled.is_set() and (
                    self.waiting_ai[0] is not ticket or self.active_ai >= self._effective('ai_turns')):
                self.condition.wait(.25)
            self.waiting_ai.remove(ticket)
            granted = not cancelled.is_set()
            if granted:
                self.active_ai += 1
            self.condition.notify_all()
        try:
            yield granted
        finally:
            if granted:
                with self.condition:
                    self.active_ai -= 1
                    self.condition.notify_all()
