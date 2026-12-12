"""Durable local project coordination for Portfolio Manager.

The canonical portfolio describes projects. This database owns claims, task plans,
and approval records. It never executes an external operation. The host owns
access to the database and calls owner controls from its trusted interface.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import sqlite3
import tempfile
import threading
import time
from uuid import uuid4

from business_portfolio.tools import build_browser


class CoordinatorError(ValueError):
    """A requested transition would violate coordinator policy."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL, stopped INTEGER NOT NULL,
    emergency INTEGER NOT NULL, max_workers INTEGER NOT NULL, mode_epoch INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY, folder TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
    state TEXT NOT NULL, session_ref TEXT, heartbeat_at REAL NOT NULL, last_error TEXT
);
CREATE TABLE IF NOT EXISTS worker_credentials (
    worker_id TEXT PRIMARY KEY REFERENCES workers(id), proof_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS worker_targets (
    worker_id TEXT PRIMARY KEY REFERENCES workers(id), project_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS worker_work_options (
    worker_id TEXT PRIMARY KEY REFERENCES workers(id), project_id TEXT NOT NULL,
    phase TEXT NOT NULL, instructions TEXT NOT NULL, model_choice TEXT NOT NULL,
    effort TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    project_id TEXT NOT NULL, id TEXT NOT NULL, position INTEGER NOT NULL,
    title TEXT NOT NULL, criteria TEXT NOT NULL, weight REAL NOT NULL,
    depends_on TEXT NOT NULL, verification TEXT, provisional INTEGER NOT NULL,
    status TEXT NOT NULL, checkpoint TEXT, evidence TEXT, updated_at REAL NOT NULL,
    PRIMARY KEY(project_id,id)
);
CREATE TABLE IF NOT EXISTS leases (
    project_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, worker_id TEXT NOT NULL UNIQUE,
    token TEXT NOT NULL UNIQUE, record_path TEXT NOT NULL, record_sha256 TEXT NOT NULL,
    expires_at REAL NOT NULL, FOREIGN KEY(worker_id) REFERENCES workers(id),
    FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,id)
);
CREATE TABLE IF NOT EXISTS task_timeout_retries (
    project_id TEXT NOT NULL, task_id TEXT NOT NULL, attempts INTEGER NOT NULL,
    PRIMARY KEY(project_id, task_id)
);
CREATE TABLE IF NOT EXISTS project_worker_starts (
    project_id TEXT PRIMARY KEY, first_claimed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS project_worker_start_migration (id INTEGER PRIMARY KEY CHECK(id=1));
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
    worker_id TEXT NOT NULL, kind TEXT NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL,
    scope TEXT NOT NULL, cost_cad REAL NOT NULL, consequences TEXT NOT NULL,
    after_action TEXT NOT NULL, record_sha256 TEXT NOT NULL, status TEXT NOT NULL,
    decision TEXT, created_at REAL NOT NULL, expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS effects (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
    approval_id TEXT NOT NULL UNIQUE, dedup_key TEXT NOT NULL, action TEXT NOT NULL,
    scope TEXT NOT NULL, cost_cad REAL NOT NULL, state TEXT NOT NULL, evidence TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(project_id,dedup_key)
);
CREATE TABLE IF NOT EXISTS effect_reviews (
    effect_id TEXT PRIMARY KEY REFERENCES effects(id), owner_note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS worker_upload_proposals (
    request_id TEXT PRIMARY KEY REFERENCES requests(id), binding TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, worker_id TEXT,
    kind TEXT NOT NULL, detail TEXT NOT NULL, created_at REAL NOT NULL
);
"""

_DISPATCH_STATES = {'planned', 'active', 'ready_for_test', 'package_ready'}
_SKIP_TYPES = {'bundled_component', 'deferred_download', 'deferred_software',
               'inventory_only', 'existing_legacy_tool', 'existing_unassessed'}
_PRIORITY = {'P1': 0, 'INTEGRATE': 1, 'P2': 2, 'P3': 3}
_TASK_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z')


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _text(value, label, limit=4000, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or '\x00' in value:
        raise CoordinatorError(f'Invalid {label}')
    if not value.strip() and not empty:
        raise CoordinatorError(f'Missing {label}')
    return value.strip()


def _digest(path):
    if build_browser.linked_input(path):
        raise CoordinatorError('Linked evidence or record is unsafe')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_path(root, path):
    """Accept an existing descendant and reject aliases before resolving it."""
    if '..' in path.parts or not path.is_relative_to(root):
        raise CoordinatorError('Path is outside the permitted directory')
    for ancestor in (path, *path.parents):
        if build_browser.linked_input(ancestor):
            raise CoordinatorError('Linked paths are unsafe')
        if ancestor == root:
            break
    return path.resolve(strict=True)


class Coordinator:
    def __init__(self, repo, db_path=None, *, max_workers=4, lease_seconds=120):
        self.repo = Path(repo).resolve(strict=True)
        self.portfolio = self.repo / 'business_portfolio'
        self.niches = self.portfolio / 'niches'
        _safe_path(self.repo, self.niches)
        if type(max_workers) is not int or not 1 <= max_workers <= 32:
            raise CoordinatorError('Worker limit must be between 1 and 32')
        if not isinstance(lease_seconds, (int, float)) or not 0 < lease_seconds <= 86400:
            raise CoordinatorError('Invalid lease duration')
        self.lease_seconds = lease_seconds
        self.db_path = Path(db_path or self.portfolio / '.local' / 'portfolio-manager' / 'coordinator.sqlite3').absolute()
        existing = next(parent for parent in self.db_path.parents if parent.exists())
        _safe_path(Path(self.db_path.anchor), existing)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        _safe_path(Path(self.db_path.anchor), self.db_path.parent)
        if self.db_path.exists() and build_browser.linked_input(self.db_path):
            raise CoordinatorError('Linked database is unsafe')
        self._catalog_lock = threading.Lock()
        self._catalog_key = None
        self._catalog_data = None
        with self._database() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(_SCHEMA)
            db.execute('INSERT OR IGNORE INTO settings(id,mode,stopped,emergency,max_workers) VALUES (1,?,0,0,?)',
                       ('human', max_workers))
        with self._database(write=True) as db:
            from .chat_attachments import initialize_attachments
            initialize_attachments(db)
            if not db.execute('SELECT 1 FROM project_worker_start_migration WHERE id=1').fetchone():
                db.execute('''INSERT OR IGNORE INTO project_worker_starts(project_id,first_claimed_at)
                              SELECT history.project_id, MIN(history.created_at) FROM history
                              JOIN workers ON workers.id=history.worker_id
                              WHERE history.kind='claimed' AND workers.kind='background' AND history.project_id IS NOT NULL
                              GROUP BY history.project_id''')
                db.execute('INSERT INTO project_worker_start_migration VALUES (1)')
            # Migrate a legacy AFK setting without carrying old approvals forward.
            if self._control(db)['mode'] != 'human':
                db.execute("UPDATE settings SET mode='human',mode_epoch=mode_epoch+1 WHERE id=1")
                db.execute("UPDATE requests SET status='revoked' WHERE status='approved'")
                self._log(db, 'mode_changed', 'human')

    @contextmanager
    def _database(self, *, write=False):
        db = sqlite3.connect(self.db_path, timeout=8, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE' if write else 'PRAGMA busy_timeout=8000')
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    def _catalog(self):
        # Reuse the portfolio's validator and derived metadata. The generated JSON
        # is a view and can lag behind canonical edits, so it is not an input.
        with self._catalog_lock:
            files = [p for p in build_browser.walk_index_inputs(self.niches)
                     if p.name == 'NICHE.json' or build_browser.project_record_path(p)]
            files.append(self.portfolio / 'research' / 'SOURCE_REGISTER.json')
            key = tuple((str(p), info.st_mtime_ns, info.st_size) for p in files for info in (p.stat(),))
            if key != self._catalog_key:
                data = build_browser.load_portfolio(self.portfolio)
                self._catalog_data = ({r['id']: r for r in data['records']}, data['niches'])
                self._catalog_key = key
            return self._catalog_data

    def _folder(self, folder):
        candidate = self.niches if folder is None or folder == '' else Path(folder)
        if not candidate.is_absolute():
            prefix = Path('business_portfolio') / 'niches'
            candidate = self.repo / candidate if candidate.is_relative_to(prefix) else self.niches / candidate
        try:
            candidate = _safe_path(self.niches, candidate)
        except OSError as exc:
            raise CoordinatorError('Choose an existing portfolio folder') from exc
        if not candidate.is_dir() or any(part.startswith('.') or part in {'private', 'projects'}
                                         for part in candidate.relative_to(self.niches).parts):
            raise CoordinatorError('Choose a folder in the project tree')
        return candidate.relative_to(self.repo).as_posix()

    @staticmethod
    def _control(db):
        row = db.execute('SELECT * FROM settings WHERE id=1').fetchone()
        return {'mode': row['mode'], 'stopped': bool(row['stopped']),
                'emergency': bool(row['emergency']), 'max_workers': row['max_workers'], 'mode_epoch': row['mode_epoch']}

    def control(self):
        with self._database() as db:
            return self._control(db)

    @staticmethod
    def _log(db, kind, detail, *, project_id=None, worker_id=None):
        db.execute('INSERT INTO history(project_id,worker_id,kind,detail,created_at) VALUES (?,?,?,?,?)',
                   (project_id, worker_id, kind, detail, time.time()))

    @staticmethod
    def _worker(db, worker_id):
        row = db.execute('SELECT * FROM workers WHERE id=?', (worker_id,)).fetchone()
        if row is None:
            raise CoordinatorError('Unknown worker')
        return row

    def worker(self, worker_id):
        """Look up one registered worker for trusted host routing."""
        with self._database() as db:
            return dict(self._worker(db, worker_id))

    def register(self, folder=None, *, kind='manual', label=None, session_ref=None, worker_key=None,
                 project_id=None, work_options=None):
        folder = self._folder(folder)
        if kind not in {'manual', 'background'}:
            raise CoordinatorError('Unknown worker kind')
        label = _text(label or 'Codex worker', 'worker label', 120)
        if session_ref is not None:
            session_ref = _text(session_ref, 'session reference', 200)
        if worker_key is not None and (kind != 'manual' or not isinstance(worker_key, str)
                                       or not re.fullmatch(r'[a-f0-9]{64}', worker_key)):
            raise CoordinatorError('Invalid chat registration key')
        if project_id is not None:
            project_id = _text(project_id, 'project ID', 120)
            records, _ = self._catalog()
            record = records.get(project_id)
            if not record or not PurePosixPath('business_portfolio/' + record['path']).is_relative_to(folder):
                raise CoordinatorError('The selected project is outside the worker folder')
        if work_options is not None:
            from portfolio_autopilot.codex_relay.config import validate_model_settings
            from .chat_attachments import prepare_attachments
            from .runner import SENSITIVE_TEXT
            if kind != 'background' or not project_id:
                raise CoordinatorError('Integrated work must target one project.')
            instructions = _text(work_options.get('instructions', ''), 'work instructions', 12000, empty=True)
            if SENSITIVE_TEXT.search(instructions):
                raise CoordinatorError('Remove protected material from the work instructions.')
            phase = work_options['phase']
            if phase not in {'working_phase_2', 'working_phase_3', 'working_phase_4'}:
                raise CoordinatorError('Choose an execution phase.')
            model, effort = work_options.get('model_choice', ''), work_options.get('effort', '')
            validate_model_settings(model, effort)
            attachments = prepare_attachments(self, work_options.get('attachments', []))
            integrated_build = work_options.get('canonical_build', False)
            public_targets = work_options.get('public_targets', False)
            adaptive = work_options.get('adaptive_plan', False)
            if adaptive:
                from .adaptive_plan import plans_for
                from .project_lifecycle import project_phase
                from .project_update import validate_verified_research
                record_file = _safe_path(self.niches, self.portfolio / record['path'])
                metadata, body = build_browser.parse_project(record_file.read_text(encoding='utf-8'), str(record_file))
                if project_phase(metadata) != phase or integrated_build or public_targets:
                    raise CoordinatorError('Adaptive work must use the current approved execution plan.')
                validate_verified_research(metadata, metadata, body)
                adaptive_plans = plans_for(metadata, phase, record['content_sha256'])
            if public_targets:
                from .public_execution import validate_targets, PHASE_KEYS
                from .project_lifecycle import project_phase
                from .project_update import validate_verified_research
                from business_portfolio.tools.income_models import PRODUCT, income_model
                record_file = _safe_path(self.niches, self.portfolio / record['path'])
                metadata, body = build_browser.parse_project(record_file.read_text(encoding='utf-8'), str(record_file))
                if phase not in PHASE_KEYS or project_phase(metadata) != phase or income_model(metadata) != PRODUCT:
                    raise CoordinatorError('Public target work requires the approved product execution phase.')
                validate_verified_research(metadata, metadata, body)
                targets = validate_targets(metadata.get('execution_targets'))[PHASE_KEYS[phase]]
            if integrated_build:
                from .development import DevelopmentScope, DevelopmentError, project_work_owner
                from .project_lifecycle import project_phase
                record_file = _safe_path(self.niches, self.portfolio / record['path'])
                metadata, _ = build_browser.parse_project(record_file.read_text(encoding='utf-8'), str(record_file))
                build_folder = (record_file.parent / 'work').relative_to(self.repo).as_posix()
                if (phase != 'working_phase_2' or project_phase(metadata) != phase
                        or record_file.name != 'project.md'
                        or project_work_owner(self.repo, build_folder) != record_file.parent):
                    raise CoordinatorError('Integrated development requires this project’s canonical work folder.')
                try:
                    DevelopmentScope.discover(self.repo, build_folder)
                except (DevelopmentError, OSError, ValueError) as error:
                    raise CoordinatorError('Cannot start an executable build: ' + str(error)) from error
        with self._database(write=True) as db:
            self._expire(db)
            control = self._control(db)
            if control['stopped'] or control['emergency']:
                raise CoordinatorError('Resume Portfolio Manager before starting a worker')
            self._worker_limit(db, control['max_workers'])
            if work_options is not None and (
                    db.execute("SELECT 1 FROM leases WHERE project_id=?", (project_id,)).fetchone()
                    or db.execute("SELECT 1 FROM worker_targets JOIN workers ON workers.id=worker_id "
                                  "WHERE project_id=? AND state='running'", (project_id,)).fetchone()):
                raise CoordinatorError('This project already has an active worker.')
            if work_options is not None and db.execute("SELECT 1 FROM sqlite_master WHERE name='portfolio_research'").fetchone():
                selection = 'business_portfolio/' + record['path']
                if db.execute("""SELECT 1 FROM portfolio_research WHERE scope=? AND status IN ('queued','running')
                        AND COALESCE(json_extract(request,'$.discovery'),0)=0""",(selection,)).fetchone():
                    raise CoordinatorError('The project is still researching or verifying its execution plan.')
            if work_options is not None and integrated_build:
                if _digest(record_file) != record['content_sha256']:
                    raise CoordinatorError('Project record changed. Reload before starting work.')
                if self._unreconciled_effect(db, project_id):
                    raise CoordinatorError('Reconcile the external effect before starting local development.')
                previous = self._tasks(db, project_id)
                if previous and all(row['provisional'] and row['status'] in {'queued', 'blocked', 'completed'}
                                    for row in previous):
                    if any(row['evidence'] and json.loads(row['evidence']).get('kind') == 'passed_test'
                           for row in previous):
                        raise CoordinatorError('Review the existing tested development candidate first.')
                    for row in previous:
                        self._log(db, 'prior_checkpoint', _json(self._task(row)), project_id=project_id)
                    db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                    db.execute('DELETE FROM task_timeout_retries WHERE project_id=?', (project_id,))
                    previous = []
                if not previous:
                    self._insert_task(db, project_id, 0, {
                        'id': 'integrated-build', 'title': 'Implement and verify the approved Phase 2 plan',
                        'criteria': 'Implement the complete Phase 2 scope in PROJECT.md, execute meaningful tests, '
                                    'and independently verify all acceptance criteria. No release or marketing actions.',
                        'weight': 1, 'depends_on': [],
                        'verification': {'kind': 'development', 'folder': build_folder}})
                elif (len(previous) == 1 and previous[0]['id'] == 'integrated-build'
                      and previous[0]['status'] == 'blocked' and not previous[0]['evidence']):
                    db.execute("UPDATE tasks SET status='queued',updated_at=? WHERE project_id=? AND id='integrated-build'",
                               (time.time(), project_id))
                    db.execute("DELETE FROM task_timeout_retries WHERE project_id=? AND task_id='integrated-build'",
                               (project_id,))
                elif any(row['status'] in {'waiting', 'reconcile', 'working'} for row in previous):
                    raise CoordinatorError('Resolve the existing milestone dependency before resuming.')
                elif not any(row['status'] == 'queued' and row['verification']
                             and json.loads(row['verification']).get('kind') == 'development' for row in previous):
                    raise CoordinatorError('The existing project plan requires review before another executable build.')
            if work_options is not None and public_targets:
                if _digest(record_file) != record['content_sha256'] or self._unreconciled_effect(db, project_id):
                    raise CoordinatorError('Reconcile the changed project or external action before continuing.')
                previous = self._tasks(db, project_id)
                plans = []
                for index, target in enumerate(targets, 1):
                    ident = f'{PHASE_KEYS[phase]}-{index:02d}'
                    plans.append(dict(id=ident, title=f"{PHASE_KEYS[phase].title()}: {target['platform']}",
                                      criteria=target['criteria'], weight=1, depends_on=[],
                                      verification=dict(kind='public_target', phase=phase, target=target,
                                                        record_sha256=record['content_sha256'])))
                if previous and all(row['provisional'] and row['status'] in {'queued', 'blocked', 'completed'} for row in previous):
                    for row in previous:
                        self._log(db, 'prior_checkpoint', _json(self._task(row)), project_id=project_id)
                    db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                    previous = []
                if not previous:
                    for position, plan in enumerate(plans):
                        self._insert_task(db, project_id, position, plan)
                elif ({row['id']: self._task(row)['verification'] for row in previous}
                      != {plan['id']: plan['verification'] for plan in plans}):
                    raise CoordinatorError('Existing milestones do not match the approved public target plan. Reconcile them first.')
                else:
                    # Older public Work runs parked on an informational manual
                    # request. Explicit Resume Work rechecks the real result,
                    # without falsely completing the request or granting authority.
                    for row in previous:
                        if row['status'] != 'waiting':
                            continue
                        requests = db.execute("""SELECT * FROM requests WHERE project_id=? AND task_id=?
                            AND status IN ('pending','deferred')""", (project_id, row['id'])).fetchall()
                        if requests and all(
                                item['kind']=='manual' and item['action']=='Review project dependency'
                                and item['cost_cad']==0 and item['record_sha256']==record['content_sha256']
                                and item['scope']=='This portfolio task only. No permission or payment is granted by recording this request.'
                                for item in requests):
                            for item in requests:
                                db.execute("UPDATE requests SET status='revoked',decision='resume_verification' WHERE id=?",
                                           (item['id'],))
                                self._log(db, 'human_recheck', item['id'], project_id=project_id, worker_id=item['worker_id'])
                            db.execute("UPDATE tasks SET status='blocked',updated_at=? WHERE project_id=? AND id=?",
                                       (time.time(), project_id, row['id']))
                    if any(row['status'] in {'working','waiting','reconcile'} for row in self._tasks(db, project_id)):
                        raise CoordinatorError('Resolve the pending owner action or reconciliation first.')
                    db.execute("UPDATE tasks SET status='queued',updated_at=? WHERE project_id=? AND status='blocked'", (time.time(), project_id))
            if work_options is not None and adaptive:
                if _digest(record_file) != record['content_sha256'] or self._unreconciled_effect(db, project_id):
                    raise CoordinatorError('Reconcile the changed record or external action before continuing.')
                previous = self._tasks(db, project_id)
                if previous and all(row['provisional'] and row['status'] in {'queued','blocked','completed'} for row in previous):
                    if any(row['evidence'] and json.loads(row['evidence']).get('kind') == 'passed_test' for row in previous):
                        raise CoordinatorError('Review the existing tested development candidate first.')
                    for row in previous:
                        self._log(db, 'prior_checkpoint', _json(self._task(row)), project_id=project_id)
                    db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                    db.execute('DELETE FROM task_timeout_retries WHERE project_id=?', (project_id,))
                    previous = []
                if not previous:
                    for position, plan in enumerate(adaptive_plans):
                        self._insert_task(db, project_id, position, plan)
                elif ({row['id']: self._task(row)['verification'] for row in previous}
                      != {plan['id']: plan['verification'] for plan in adaptive_plans}):
                    raise CoordinatorError('The retained milestones do not match this approved phase. Reconcile before continuing.')
                elif any(row['status'] in {'working','waiting','reconcile'} for row in previous):
                    raise CoordinatorError('Resolve the retained owner action or reconciliation first.')
                else:
                    db.execute("UPDATE tasks SET status='queued',updated_at=? WHERE project_id=? AND status='blocked'",
                               (time.time(), project_id))
            worker_id = uuid4().hex
            db.execute('INSERT INTO workers VALUES (?,?,?,?,?,?,?,NULL)',
                       (worker_id, folder, kind, label, 'running', session_ref, time.time()))
            if worker_key:
                db.execute('INSERT INTO worker_credentials VALUES (?,?)',
                           (worker_id, hashlib.sha256(worker_key.encode()).hexdigest()))
            if project_id:
                db.execute('INSERT INTO worker_targets VALUES (?,?)', (worker_id, project_id))
            if work_options is not None:
                from .chat_attachments import initialize_attachments, store_attachments
                initialize_attachments(db)
                db.execute('INSERT INTO worker_work_options VALUES (?,?,?,?,?,?,?)',
                           (worker_id, project_id, phase, instructions, model, effort, time.time()))
                store_attachments(db, 'project-work', worker_id, attachments)
            self._log(db, 'worker_registered', label, worker_id=worker_id)
            return dict(self._worker(db, worker_id))

    def integrated_worker(self, worker_id):
        with self._database() as db:
            return db.execute('SELECT 1 FROM worker_work_options WHERE worker_id=?', (worker_id,)).fetchone() is not None

    def project_work_history(self, project_id):
        """Local UI history; never return attachment contents in a status response."""
        with self._database() as db:
            rows = db.execute("""SELECT o.*,w.state,w.last_error,w.session_ref
                FROM worker_work_options o JOIN workers w ON w.id=o.worker_id
                WHERE o.project_id=? ORDER BY o.created_at,o.worker_id""", (project_id,)).fetchall()
            events = {}
            for event in db.execute("""SELECT worker_id,kind,detail FROM history WHERE project_id=?
                    AND kind IN ('work_reply','work_acceptance') ORDER BY sequence""", (project_id,)):
                events.setdefault(event['worker_id'], []).append(dict(kind=event['kind'], detail=event['detail']))
            result = []
            for row in rows:
                names = db.execute("""SELECT json_extract(j.value,'$.name') FROM portfolio_chat_attachments a,
                    json_each(a.payload) j WHERE a.owner='project-work' AND a.turn_id=?""",
                                   (row['worker_id'],)).fetchall()
                result.append(dict(row, events=events.get(row['worker_id'], []),
                                   attachment_names=[value[0] for value in names]))
            return result

    def record_work_reply(self, worker_id, lease_token, kind, summary):
        from portfolio_autopilot.codex_relay.diagnostics import sanitize
        from .runner import SENSITIVE_TEXT
        if kind not in {'work_reply','work_acceptance'}:
            raise CoordinatorError('Invalid Work conversation event.')
        value = sanitize(summary)[:24000]
        if not value.strip():
            return
        if SENSITIVE_TEXT.search(value):
            value = 'The response contained protected material and was not retained.'
        with self._database(write=True) as db:
            lease = self._lease(db,worker_id,lease_token)
            if db.execute('SELECT 1 FROM worker_work_options WHERE worker_id=?',(worker_id,)).fetchone():
                self._log(db,kind,value,project_id=lease['project_id'],worker_id=worker_id)

    def verify_manual_worker(self, worker_id, worker_key):
        if not isinstance(worker_key, str) or not re.fullmatch(r'[a-f0-9]{64}', worker_key):
            raise CoordinatorError('Use the private key returned by chat registration')
        with self._database() as db:
            row = db.execute('SELECT proof_hash FROM worker_credentials WHERE worker_id=?', (worker_id,)).fetchone()
        if row is None or not secrets.compare_digest(row['proof_hash'], hashlib.sha256(worker_key.encode()).hexdigest()):
            raise CoordinatorError('The chat registration key does not match this worker')

    @staticmethod
    def _worker_limit(db, maximum):
        if db.execute("SELECT COUNT(*) FROM workers WHERE state='running'").fetchone()[0] >= maximum:
            raise CoordinatorError('The worker limit has been reached')

    def set_mode(self, mode):
        if mode not in {'afk', 'human'}:
            raise CoordinatorError('Invalid availability value')
        # Keep the old API shape; availability is always human.
        mode = 'human'
        with self._database(write=True) as db:
            previous = self._control(db)['mode']
            if mode != previous:
                db.execute('UPDATE settings SET mode=?,mode_epoch=mode_epoch+1 WHERE id=1', (mode,))
                db.execute("UPDATE requests SET status='revoked' WHERE status='approved'")
                self._log(db, 'mode_changed', mode)
            return self._control(db)

    def _withdraw(self, db, lease, reason):
        db.execute("UPDATE tasks SET status='reconcile',checkpoint=?,updated_at=? WHERE project_id=? AND id=?",
                   (reason, time.time(), lease['project_id'], lease['task_id']))
        db.execute("UPDATE workers SET state='paused',last_error=? WHERE id=?", (reason, lease['worker_id']))
        db.execute('DELETE FROM leases WHERE token=?', (lease['token'],))
        self._log(db, 'reconciliation_required', reason,
                  project_id=lease['project_id'], worker_id=lease['worker_id'])

    def _expire(self, db):
        for lease in db.execute('SELECT * FROM leases WHERE expires_at<=?', (time.time(),)).fetchall():
            self._withdraw(db, lease, 'Worker contact was lost. Review the checkpoint and any external effects before resuming.')
        now = time.time()
        db.execute("UPDATE requests SET status='expired' WHERE status IN ('approved','manual_completed') AND expires_at<=?", (now,))
        expired = db.execute("SELECT DISTINCT project_id,task_id FROM requests WHERE status IN ('pending','deferred') AND expires_at<=?", (now,)).fetchall()
        db.execute("UPDATE requests SET status='expired' WHERE status IN ('pending','deferred') AND expires_at<=?", (now,))
        for row in expired:
            db.execute("UPDATE tasks SET status='blocked',checkpoint=?,updated_at=? WHERE project_id=? AND id=? AND status='waiting'",
                       ('The human request expired. Review the task before asking again.', now, row['project_id'], row['task_id']))
        db.execute("""UPDATE workers SET state='paused',last_error=? WHERE state='running' AND kind='manual' AND heartbeat_at<=?
                   AND id NOT IN (SELECT worker_id FROM leases)""",
                   ('Worker contact was lost. Resume or attach again to continue.', now - self.lease_seconds * 2))

    def recover_controller(self, *, include_manual=False):
        """Called once by a newly started singleton host before worker restore.

        An independently connected manual chat still owns its claim and must
        heartbeat it. Every background execution belonged to the previous host.
        """
        with self._database(write=True) as db:
            self._expire(db)
            leases = db.execute('SELECT leases.* FROM leases JOIN workers ON workers.id=leases.worker_id '
                                'WHERE workers.kind=? OR ?', ('background', int(include_manual))).fetchall()
            for lease in leases:
                self._withdraw(db, lease, 'The controller restarted during work. Review the saved checkpoint before resuming.')
            return len(leases)

    def stop_all(self, *, emergency=False):
        with self._database(write=True) as db:
            db.execute('UPDATE settings SET stopped=1,emergency=MAX(emergency,?),mode_epoch=mode_epoch+1 WHERE id=1',
                       (int(emergency),))
            db.execute("UPDATE requests SET status='revoked' WHERE status='approved'")
            for lease in db.execute('SELECT * FROM leases').fetchall():
                self._withdraw(db, lease, 'Stopped by the owner. Review the checkpoint before restarting this task.')
            db.execute("UPDATE workers SET state='paused' WHERE state='running'")
            self._log(db, 'emergency_stop' if emergency else 'stop_all', 'Stopped by owner')
            return self._control(db)

    def resume(self, *, clear_emergency=False):
        with self._database(write=True) as db:
            if self._control(db)['emergency'] and not clear_emergency:
                raise CoordinatorError('Emergency Stop requires an explicit reset')
            db.execute('UPDATE settings SET stopped=0,emergency=0 WHERE id=1')
            self._log(db, 'resumed', 'Owner resumed the coordinator')
            return self._control(db)

    def set_worker_state(self, worker_id, state):
        if state not in {'running', 'paused', 'stopped'}:
            raise CoordinatorError('Unknown worker state')
        with self._database(write=True) as db:
            worker = self._worker(db, worker_id)
            if state == 'running' and worker['state'] != 'running':
                control = self._control(db)
                if control['stopped'] or control['emergency']:
                    raise CoordinatorError('Resume Portfolio Manager before starting a worker')
                self._worker_limit(db, control['max_workers'])
            if state != 'running':
                lease = db.execute('SELECT * FROM leases WHERE worker_id=?', (worker_id,)).fetchone()
                if lease:
                    self._withdraw(db, lease, 'Worker interrupted. Review the checkpoint before retrying.')
            db.execute('UPDATE workers SET state=?,heartbeat_at=? WHERE id=?', (state, time.time(), worker_id))
            return dict(self._worker(db, worker_id))

    @staticmethod
    def _canonical_eligible(record):
        from business_portfolio.tools.project_workflow import phase_of
        return (phase_of(record) != 'complete' and record['work_state'] in _DISPATCH_STATES
                and record['record_type'] not in _SKIP_TYPES
                and record.get('planning_lane') != 'queued')

    @staticmethod
    def _tasks(db, project_id):
        return db.execute('SELECT * FROM tasks WHERE project_id=? ORDER BY position', (project_id,)).fetchall()

    @staticmethod
    def _task(row):
        task = dict(row)
        task['depends_on'] = json.loads(task['depends_on'])
        task['verification'] = json.loads(task['verification']) if task['verification'] else None
        task['evidence'] = json.loads(task['evidence']) if task['evidence'] else None
        task['provisional'] = bool(task['provisional'])
        return task

    @staticmethod
    def _insert_task(db, project_id, position, milestone, *, provisional=False):
        db.execute("""INSERT INTO tasks(project_id,id,position,title,criteria,weight,depends_on,
                   verification,provisional,status,updated_at) VALUES (?,?,?,?,?,?,?,?,?,'queued',?)""",
                   (project_id, milestone['id'], position, milestone['title'], milestone['criteria'],
                    milestone['weight'], _json(milestone['depends_on']),
                    _json(milestone['verification']) if milestone['verification'] else None,
                    int(provisional), time.time()))

    def configure_plan(self, project_id, milestones):
        records, _ = self._catalog()
        if project_id not in records:
            raise CoordinatorError('Unknown project')
        if not isinstance(milestones, list) or not 1 <= len(milestones) <= 100:
            raise CoordinatorError('Provide between 1 and 100 milestones')
        plan = {}
        for raw in milestones:
            if not isinstance(raw, dict):
                raise CoordinatorError('Invalid milestone')
            name = _text(raw.get('id'), 'milestone ID', 80)
            if not _TASK_ID.fullmatch(name) or name in plan:
                raise CoordinatorError('Invalid or duplicate milestone ID')
            weight = raw.get('weight')
            if type(weight) not in (int, float) or not math.isfinite(weight) or not 0 < weight <= 100000:
                raise CoordinatorError('Milestone weight must be positive and finite')
            deps = raw.get('depends_on', [])
            if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
                raise CoordinatorError('Invalid task dependencies')
            verification = raw.get('verification')
            if verification is not None:
                if not isinstance(verification, dict):
                    raise CoordinatorError('Invalid milestone verification')
                if verification.get('kind') == 'development' and set(verification) == {'kind', 'folder'}:
                    from .development import DevelopmentError, DevelopmentScope
                    try:
                        DevelopmentScope.discover(self.repo, verification['folder'])
                    except (DevelopmentError, TypeError, OSError) as error:
                        raise CoordinatorError('Choose a tracked source folder with supported tests') from error
                elif (set(verification) != {'kind', 'name'} or verification.get('kind') != 'artifact'
                      or not isinstance(verification.get('name'), str)
                      or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\.(md|txt|json|csv)', verification['name'])):
                    raise CoordinatorError('Artifact verification requires a simple text filename')
            plan[name] = dict(id=name, title=_text(raw.get('title'), 'milestone title', 500),
                              criteria=_text(raw.get('criteria'), 'completion criteria'), weight=weight,
                              depends_on=deps, verification=verification)
        self._validate_dependencies(plan)
        with self._database(write=True) as db:
            previous = self._tasks(db, project_id)
            if any(row['status'] != 'queued' and not row['provisional'] for row in previous):
                raise CoordinatorError('Existing verified or in-progress milestones must be preserved')
            if any(row['status'] in {'working', 'waiting', 'reconcile'} for row in previous):
                raise CoordinatorError('Finish or reconcile current work before replacing the plan')
            for row in previous:
                if row['checkpoint']:
                    self._log(db, 'prior_checkpoint', _json(self._task(row)), project_id=project_id)
            db.execute("UPDATE requests SET status='revoked' WHERE project_id=? AND status IN ('approved','manual_completed')",
                       (project_id,))
            db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
            db.execute('DELETE FROM task_timeout_retries WHERE project_id=?', (project_id,))
            for position, milestone in enumerate(plan.values()):
                self._insert_task(db, project_id, position, milestone)
            self._log(db, 'plan_configured', f'{len(plan)} milestones', project_id=project_id)
            return [self._task(row) for row in self._tasks(db, project_id)]

    @staticmethod
    def _validate_dependencies(plan):
        visited = set()
        active = set()

        def visit(name):
            if name in active:
                raise CoordinatorError('Task dependencies contain a cycle')
            if name not in plan:
                raise CoordinatorError('Unknown task dependency')
            if name in visited:
                return
            active.add(name)
            for dep in plan[name]['depends_on']:
                visit(dep)
            active.remove(name)
            visited.add(name)

        for name in plan:
            visit(name)

    def _ready_task(self, record, rows):
        if not rows:
            return None
        completed = {row['id'] for row in rows if row['status'] == 'completed' and self._evidence_valid(record['id'], row)}
        for row in rows:
            if row['status'] == 'queued' and set(json.loads(row['depends_on'])).issubset(completed):
                return row
        return None

    @staticmethod
    def _project_dependencies(record, records, verified):
        deps = record.get('depends_on', [])
        return (isinstance(deps, list) and all(isinstance(dep, str) and dep in records
                    and dep in verified for dep in deps))

    def _verified_projects(self, tasks_by_id):
        return {pid for pid, tasks in tasks_by_id.items() if tasks and
                all(row['status'] == 'completed' and not row['provisional']
                    and self._evidence_valid(pid, row) for row in tasks)}

    def claim(self, worker_id, *, project_id=None):
        if project_id is not None:
            project_id = _text(project_id, 'project ID', 120)
        records, _ = self._catalog()
        with self._database(write=True) as db:
            self._expire(db)
            worker = self._worker(db, worker_id)
            target = db.execute('SELECT project_id FROM worker_targets WHERE worker_id=?', (worker_id,)).fetchone()
            if target:
                if project_id is not None and project_id != target['project_id']:
                    raise CoordinatorError('This worker is assigned to another project')
                project_id = target['project_id']
            control = self._control(db)
            if control['stopped'] or control['emergency'] or worker['state'] != 'running':
                return None
            existing = db.execute('SELECT * FROM leases WHERE worker_id=?', (worker_id,)).fetchone()
            if existing:
                raise CoordinatorError('Worker already has an active claim')
            leased = {row[0] for row in db.execute('SELECT project_id FROM leases')}
            if len(leased) >= control['max_workers']:
                return None
            tasks_by_id = self._tasks_by_id(db)
            verified = self._verified_projects(tasks_by_id)
            candidates = sorted(records.values(), key=lambda r: (_PRIORITY.get(r['priority'], 10),
                                r['work_state'] != 'active', r['id']))
            for record in candidates:
                pid = record['id']
                if ((project_id is not None and pid != project_id)
                    or pid in leased or not self._canonical_eligible(record)
                    or not PurePosixPath('business_portfolio/' + record['path']).is_relative_to(worker['folder'])
                    or not self._project_dependencies(record, records, verified)
                    or self._unreconciled_effect(db, pid)):
                    continue
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='portfolio_research'").fetchone():
                    if db.execute("""SELECT 1 FROM portfolio_research WHERE scope=? AND status IN ('queued','running')
                            AND COALESCE(json_extract(request,'$.discovery'),0)=0""",
                            ('business_portfolio/' + record['path'],)).fetchone():
                        continue
                rows = tasks_by_id.get(pid, [])
                if record.get('phase_plan') and not rows:
                    continue  # Only phase-aware Work may install an approved structured plan.
                if not rows:
                    provisional = {'id': 'next-action', 'title': record['next_action'],
                                   'criteria': 'Record verified work and the next safe step for this project.',
                                   'weight': 1, 'depends_on': [], 'verification': None}
                    self._insert_task(db, pid, 0, provisional, provisional=True)
                    rows = self._tasks(db, pid)
                task = self._ready_task(record, rows)
                if task is None or any(row['status'] == 'reconcile' for row in rows):
                    continue
                rule = json.loads(task['verification']) if task['verification'] else {}
                if rule.get('kind') in {'adaptive', 'public_target'} or task['id'] == 'integrated-build':
                    options = db.execute('SELECT phase FROM worker_work_options WHERE worker_id=? AND project_id=?',
                                         (worker_id, pid)).fetchone()
                    from business_portfolio.tools.project_workflow import phase_of
                    if not options or options['phase'] != rule.get('phase', 'working_phase_2') or phase_of(record) != options['phase']:
                        continue
                record_path = 'business_portfolio/' + record['path']
                if _digest(_safe_path(self.niches, self.repo / record_path)) != record['content_sha256']:
                    continue  # Catalog changed during selection. A later claim re-reads it.
                token = uuid4().hex
                now = time.time()
                db.execute('INSERT INTO leases VALUES (?,?,?,?,?,?,?)',
                           (pid, task['id'], worker_id, token, record_path, record['content_sha256'], now + self.lease_seconds))
                if worker['kind'] == 'background':
                    db.execute('INSERT OR IGNORE INTO project_worker_starts VALUES (?,?)', (pid, now))
                db.execute("UPDATE tasks SET status='working',updated_at=? WHERE project_id=? AND id=?", (now, pid, task['id']))
                db.execute('UPDATE workers SET heartbeat_at=?,last_error=NULL WHERE id=?', (now, worker_id))
                self._log(db, 'claimed', task['id'], project_id=pid, worker_id=worker_id)
                lease = db.execute('SELECT * FROM leases WHERE token=?', (token,)).fetchone()
                return self._claim_info(db, lease)
            db.execute('UPDATE workers SET heartbeat_at=? WHERE id=?', (time.time(), worker_id))
            return None

    @staticmethod
    def _tasks_by_id(db):
        tasks = {}
        for row in db.execute('SELECT * FROM tasks ORDER BY project_id,position'):
            tasks.setdefault(row['project_id'], []).append(row)
        return tasks

    @staticmethod
    def _unreconciled_effect(db, project_id):
        return bool(db.execute("SELECT 1 FROM effects WHERE project_id=? AND state='uncertain'", (project_id,)).fetchone())

    def _claim_info(self, db, lease):
        task = self._task(db.execute('SELECT * FROM tasks WHERE project_id=? AND id=?',
                                    (lease['project_id'], lease['task_id'])).fetchone())
        requests = db.execute("SELECT * FROM requests WHERE project_id=? AND task_id=? AND status IN ('approved','manual_completed') AND expires_at>?",
                              (lease['project_id'], lease['task_id'], time.time())).fetchall()
        options = db.execute('SELECT * FROM worker_work_options WHERE worker_id=?',
                             (lease['worker_id'],)).fetchone()
        work = {}
        if options:
            from .chat_attachments import load_attachments
            work = dict(options)
            work['attachments'] = load_attachments(db, 'project-work', lease['worker_id'])
            # Resume from the same project's earlier owner instructions and
            # attachments in the same phase, without treating them as new grants.
            prior = db.execute("""SELECT worker_id,instructions FROM worker_work_options
                WHERE project_id=? AND phase=? AND worker_id!=? ORDER BY created_at DESC LIMIT 12""",
                (lease['project_id'], work['phase'], lease['worker_id'])).fetchall()
            if not work['instructions']:
                work['instructions'] = next((r['instructions'] for r in prior if r['instructions']), '')
            if not work['attachments']:
                for row in prior:
                    entries = load_attachments(db, 'project-work', row['worker_id'])
                    if entries:
                        work['attachments'] = entries
                        break
            history = db.execute("""SELECT kind,detail FROM history WHERE project_id=?
                AND kind IN ('work_reply','work_acceptance') ORDER BY sequence DESC LIMIT 12""",
                (lease['project_id'],)).fetchall()
            work['prior_work'] = [dict(kind=r['kind'],detail=r['detail'][:3000]) for r in reversed(history)]
        adaptive_inputs = {}
        rule = task.get('verification') or {}
        if rule.get('kind') == 'adaptive':
            from .adaptive_plan import published_manifest
            from .adaptive_execution import read_receipt
            meta, _ = build_browser.parse_project(self._record_path(lease).read_text(encoding='utf-8'))
            known = published_manifest(meta, rule['phase'])
            for row in self._tasks(db, lease['project_id']):
                if row['status'] != 'completed':
                    continue
                previous = self._task(row)
                if (previous.get('verification') or {}).get('kind') != 'adaptive' or not self._evidence_valid(lease['project_id'], row):
                    continue
                known.update(read_receipt(self, previous['evidence']['path'], lease['project_id'], previous)['outputs'])
            if not set(rule['spec']['inputs']) <= set(known):
                raise CoordinatorError('The required prior deliverables have not been verified.')
            adaptive_inputs = {name: known[name] for name in rule['spec']['inputs']}
        return {'project_id': lease['project_id'], 'record_path': lease['record_path'], 'work_options': work,
                'adaptive_inputs': adaptive_inputs,
                'record_sha256': lease['record_sha256'], 'lease_token': lease['token'],
                'worker_id': lease['worker_id'], 'task_id': lease['task_id'], 'task': task,
                'checkpoint': task['checkpoint'], 'human_responses': [self._request(row) for row in requests
                                                                      if row['record_sha256'] == lease['record_sha256']],
                'prior_artifacts': self._prior_artifacts(db, lease['project_id']),
                'expires_at': lease['expires_at']}

    def _prior_artifacts(self, db, project_id):
        rows = [self._task(row) for row in self._tasks(db, project_id) if row['status'] == 'completed']
        rows.extend(json.loads(row['detail']) for row in db.execute(
            "SELECT detail FROM history WHERE project_id=? AND kind='prior_checkpoint' ORDER BY sequence DESC LIMIT 20",
            (project_id,)))
        artifacts = []
        seen = set()
        for row in sorted(rows, key=lambda item: item['updated_at'], reverse=True):
            evidence = row.get('evidence')
            if not evidence or evidence['path'] in seen:
                continue
            try:
                self._verify_evidence(project_id, evidence, row)
            except (ValueError, OSError):
                continue
            artifacts.append(evidence)
            seen.add(evidence['path'])
            if len(artifacts) == 3:
                break
        return artifacts

    def _lease(self, db, worker_id, token):
        lease = db.execute('SELECT * FROM leases WHERE worker_id=? AND token=? AND expires_at>?',
                           (worker_id, token, time.time())).fetchone()
        control = self._control(db)
        if lease is None or control['stopped'] or control['emergency'] or self._worker(db, worker_id)['state'] != 'running':
            raise CoordinatorError('The worker claim is no longer active')
        return lease

    def heartbeat(self, worker_id, lease_token):
        with self._database(write=True) as db:
            self._expire(db)
            try:
                self._lease(db, worker_id, lease_token)
            except CoordinatorError:
                return False
            now = time.time()
            db.execute('UPDATE leases SET expires_at=? WHERE token=?', (now + self.lease_seconds, lease_token))
            db.execute('UPDATE workers SET heartbeat_at=? WHERE id=?', (now, worker_id))
            return True

    def _record_path(self, lease):
        path = _safe_path(self.niches, self.repo / lease['record_path'])
        if _digest(path) != lease['record_sha256']:
            raise CoordinatorError('Project record changed. Reconcile before applying this work.')
        return path

    def guard_lease(self, worker_id, lease_token, callback):
        """Run a short, trusted host-only publication callback under the claim lock."""
        with self._database(write=True) as db:
            lease = self._lease(db, worker_id, lease_token)
            self._record_path(lease)
            return callback(self._claim_info(db, lease))

    def set_development_scope(self, worker_id, lease_token, *, expected_sha256, folder):
        """Bind a claimed manual task to a tracked source folder for later dispatch."""
        from .development import DevelopmentError, DevelopmentScope, project_work_owner
        try:
            scope = DevelopmentScope.discover(self.repo, folder)
        except DevelopmentError as error:
            raise CoordinatorError(str(error)) from error
        except (TypeError, OSError) as error:
            raise CoordinatorError('Choose a tracked source folder with supported tests') from error
        with self._database(write=True) as db:
            lease = self._lease(db, worker_id, lease_token)
            worker = self._worker(db, worker_id)
            if worker['kind'] != 'manual':
                raise CoordinatorError('Only a manually claimed task can change its development scope')
            if expected_sha256 != lease['record_sha256']:
                raise CoordinatorError('The project record hash changed. Refresh the task before configuring it')
            record = self._record_path(lease)
            owner = project_work_owner(self.repo, scope.folder)
            if owner is not None and owner.resolve() != record.parent.resolve():
                raise CoordinatorError('A first build must use the selected project’s own work folder')
            verification = {'kind': 'development', 'folder': scope.folder}
            db.execute('UPDATE tasks SET verification=?,updated_at=? WHERE project_id=? AND id=?',
                       (_json(verification), time.time(), lease['project_id'], lease['task_id']))
            self._log(db, 'development_scope', scope.folder,
                      project_id=lease['project_id'], worker_id=worker_id)
            return self._claim_info(db, lease)

    def apply_checkpoint(self, worker_id, lease_token, *, expected_sha256, text):
        """Append an exact, validated canonical checkpoint under the claim lock."""
        if not isinstance(text, str) or len(text) > 500_000:
            raise CoordinatorError('Invalid checkpoint document')
        with self._database(write=True) as db:
            lease = self._lease(db, worker_id, lease_token)
            path = self._record_path(lease)
            if lease['record_sha256'] != expected_sha256:
                raise CoordinatorError('Checkpoint is based on a stale project record')
            old_meta, old_body = build_browser.parse_project(path.read_text(encoding='utf-8'))
            new_meta, new_body = build_browser.parse_project(text)
            if new_meta != old_meta or not new_body.startswith(old_body + '\n'):
                raise CoordinatorError('Checkpoint must preserve metadata and append to the existing record')
            self._record_path(lease)
            build_browser.atomic_text(path, text)
            digest = _digest(path)
            db.execute('UPDATE leases SET record_sha256=? WHERE token=?', (digest, lease_token))
            self._log(db, 'canonical_checkpoint', digest, project_id=lease['project_id'], worker_id=worker_id)
            return {'record_path': lease['record_path'], 'record_sha256': digest}

    def _verify_evidence(self, project_id, evidence, task=None):
        if not isinstance(evidence, dict) or evidence.get('kind') not in {'verified_artifact', 'passed_test', 'verified_public_target', 'verified_adaptive_milestone'}:
            raise CoordinatorError('Completion requires an artifact or test result verified by the host')
        name = _text(evidence.get('path'), 'evidence path', 600)
        expected = evidence.get('sha256')
        if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise CoordinatorError('Completion evidence requires a SHA-256 digest')
        path = Path(name)
        if not path.is_absolute():
            path = self.repo / path
        # A private artifact is scoped by the verified task's lease, never by
        # a model-controlled URL or by a general repository file path.
        scopes = (self.portfolio / 'results' / project_id, self.db_path.parent / 'worker-runs' / project_id)
        scope = next((r for r in scopes if path.is_relative_to(r)), None)
        if scope is None:
            raise CoordinatorError('Evidence is outside the project result or private state directory')
        try:
            root = self.portfolio if scope.is_relative_to(self.portfolio) else self.db_path.parent
            resolved = _safe_path(root, path)
            if not resolved.is_file() or resolved.stat().st_size > 8_000_000 or _digest(resolved) != expected:
                raise CoordinatorError('Completion evidence is missing or has changed')
        except OSError as exc:
            raise CoordinatorError('Completion evidence is unavailable') from exc
        if evidence['kind'] == 'verified_adaptive_milestone' and (not task or (task.get('verification') or {}).get('kind') != 'adaptive'):
            raise CoordinatorError('Adaptive evidence is restricted to its approved milestone.')
        if evidence['kind'] == 'verified_public_target' and (not task or (task.get('verification') or {}).get('kind') != 'public_target'):
            raise CoordinatorError('Public evidence is restricted to an approved public milestone.')
        if task and task.get('verification'):
            rule = task['verification']
            if rule.get('kind') == 'adaptive':
                from .adaptive_execution import read_receipt
                if (evidence['kind'] != 'verified_adaptive_milestone' or resolved.name != 'verified-adaptive-milestone.json'
                        or scope != self.db_path.parent / 'worker-runs' / project_id):
                    raise CoordinatorError('Adaptive milestones need host-generated verification receipts.')
                read_receipt(self, resolved, project_id, task)
                records, _ = self._catalog()
                if not records.get(project_id) or records[project_id]['content_sha256'] != rule['record_sha256']:
                    raise CoordinatorError('The approved plan changed after milestone verification.')
                return dict(kind=evidence['kind'], path=name, sha256=expected, verified_at=time.time())
            if rule.get('kind') == 'public_target':
                from .public_execution import read_receipt
                if evidence['kind'] != 'verified_public_target' or resolved.name != 'verified-public-target.json' or scope != self.db_path.parent / 'worker-runs' / project_id:
                    raise CoordinatorError('Public completion needs independent host-generated evidence.')
                read_receipt(resolved, project_id, task)
                records, _ = self._catalog()
                if not records.get(project_id) or records[project_id]['content_sha256'] != rule['record_sha256']:
                    raise CoordinatorError('The approved project changed after public verification.')
                return dict(kind=evidence['kind'], path=name, sha256=expected, verified_at=time.time())
            if rule.get('kind') == 'development':
                if evidence.get('kind') != 'passed_test' or type(evidence.get('tests_run')) is not int or evidence['tests_run'] < 1:
                    raise CoordinatorError('Development completion requires a successful sandbox check')
                automated = evidence.get('independent_review')
                if automated:
                    from .integrated_build import validate_review_receipt
                    if task['id'] != 'integrated-build':
                        raise CoordinatorError('Automated acceptance is limited to the integrated build milestone.')
                    review = validate_review_receipt(resolved, expected, project_id, automated)
                    note = None
                else:
                    note = _text(evidence.get('owner_review'), 'owner acceptance review', 6000)
                from .applied_verification import validate_applied
                from .development import DevelopmentError
                try:
                    report, _, _ = validate_applied(self.repo, self.db_path.parent, resolved, expected)
                except DevelopmentError as exc:
                    raise CoordinatorError(str(exc)) from exc
                records, _ = self._catalog()
                if not records.get(project_id) or records[project_id]['content_sha256'] != report['record_sha256']:
                    raise CoordinatorError('The project record changed after the candidate was verified')
                accepted = {'kind': evidence['kind'], 'path': name, 'sha256': expected,
                            'verified_at': evidence.get('verified_at', time.time()),
                            'tests_run': evidence['tests_run']}
                if automated:
                    accepted['independent_review'] = automated
                    if (review['record_sha256'] != report['record_sha256']
                            or Path(rule['folder']) != Path(self.portfolio / records[project_id]['path']).parent.relative_to(self.repo) / 'work'):
                        raise CoordinatorError('Independent review is not bound to the canonical project scope.')
                else:
                    accepted['owner_review'] = note
                return accepted
            if resolved.name != rule['name']:
                raise CoordinatorError('Completion evidence does not match the milestone verification rule')
        return {'kind': evidence['kind'], 'path': name, 'sha256': expected, 'verified_at': time.time()}

    def _evidence_valid(self, project_id, row):
        try:
            self._verify_evidence(project_id, json.loads(row['evidence']) if row['evidence'] else None, self._task(row))
        except (ValueError, OSError, TypeError):
            return False
        return True

    def candidate_evidence(self, project_id, task_id):
        """Return only a blocked development task's host-verified candidate."""
        with self._database() as db:
            return self._candidate_evidence(db, project_id, task_id)

    def _candidate_evidence(self, db, project_id, task_id):
        row = db.execute('SELECT * FROM tasks WHERE project_id=? AND id=?',
                         (project_id, task_id)).fetchone()
        if not row:
            raise CoordinatorError('Unknown development task')
        task = self._task(row)
        if (task['status'] != 'blocked' or not task['verification'] or
                task['verification'].get('kind') != 'development' or not task['evidence']):
            raise CoordinatorError('This task has no candidate awaiting review')
        if db.execute('SELECT 1 FROM leases WHERE project_id=?', (project_id,)).fetchone():
            raise CoordinatorError('The project has active work. Review this candidate after it stops')
        return self._verify_evidence(project_id, task['evidence'])

    def guard_candidate(self, project_id, task_id, callback):
        """Keep coordinator claims and plan edits out during candidate integration."""
        with self._database(write=True) as db:
            return callback(self._candidate_evidence(db, project_id, task_id))

    def record_candidate_check(self, project_id, task_id, callback):
        """Persist a host check while keeping the task blocked for criteria review."""
        with self._database(write=True) as db:
            control = self._control(db)
            if control['stopped'] or control['emergency']:
                raise CoordinatorError('Resume Portfolio Manager before recording verification')
            evidence = self._candidate_evidence(db, project_id, task_id)
            result = callback(evidence)
            if (not isinstance(result, dict) or type(result.get('tests_run')) is not int
                    or result['tests_run'] < 1 or not re.fullmatch(r'[0-9a-f]{64}',
                                                                     str(result.get('candidate_sha256', '')))
                    or result['candidate_sha256'] != evidence['sha256']):
                raise CoordinatorError('Invalid candidate verification result')
            self._log(db, 'candidate_verified', _json({
                'task_id': task_id, 'candidate_sha256': result['candidate_sha256'],
                'tests_run': result['tests_run'],
            }), project_id=project_id)
            return result

    def complete_candidate(self, project_id, task_id, *, note):
        """Accept a development milestone after owner review and a current host check."""
        note = _text(note, 'owner acceptance review', 6000)
        with self._database(write=True) as db:
            control = self._control(db)
            if control['stopped'] or control['emergency']:
                raise CoordinatorError('Resume Portfolio Manager before completing a task')
            evidence = self._candidate_evidence(db, project_id, task_id)
            task = self._task(db.execute('SELECT * FROM tasks WHERE project_id=? AND id=?',
                                         (project_id, task_id)).fetchone())
            checks = db.execute("SELECT detail FROM history WHERE project_id=? AND kind='candidate_verified' ORDER BY sequence DESC",
                                (project_id,)).fetchall()
            verified = None
            for row in checks:
                data = json.loads(row['detail'])
                if data.get('task_id') == task_id and data.get('candidate_sha256') == evidence['sha256']:
                    verified = data
                    break
            if not verified:
                raise CoordinatorError('Verify the applied changes before completing this task')
            completed = self._verify_evidence(project_id, {**evidence, 'tests_run': verified['tests_run'],
                                                             'owner_review': note}, task)
            db.execute("UPDATE tasks SET status='completed',checkpoint=?,evidence=?,updated_at=? WHERE project_id=? AND id=?",
                       (note, _json(completed), time.time(), project_id, task_id))
            self._log(db, 'owner_completed', note, project_id=project_id)
            return self._task(db.execute('SELECT * FROM tasks WHERE project_id=? AND id=?',
                                         (project_id, task_id)).fetchone())

    def finish(self, worker_id, lease_token, *, outcome, summary, evidence=None, session_ref=None,
               timeout_retry_limit=None):
        transitions = {'completed': 'completed', 'blocked': 'blocked', 'waiting': 'waiting',
                       'paused': 'queued', 'retry': 'queued'}
        if outcome not in transitions:
            raise CoordinatorError('Unknown task outcome')
        if timeout_retry_limit is not None and (outcome != 'retry' or type(timeout_retry_limit) is not int
                                                or not 0 <= timeout_retry_limit <= 100):
            raise CoordinatorError('Invalid automatic timeout retry limit')
        summary = _text(summary, 'checkpoint summary', 12000)
        if session_ref is not None:
            session_ref = _text(session_ref, 'session reference', 200)
        with self._database(write=True) as db:
            lease = self._lease(db, worker_id, lease_token)
            pid, task_id = lease['project_id'], lease['task_id']
            verified = None
            status = transitions[outcome]
            if self._unreconciled_effect(db, pid):
                status = 'reconcile'
            elif timeout_retry_limit is not None:
                row = db.execute('SELECT attempts FROM task_timeout_retries WHERE project_id=? AND task_id=?',
                                 (pid, task_id)).fetchone()
                attempts = row['attempts'] if row else 0
                if attempts >= timeout_retry_limit:
                    status = 'blocked'
                    summary += ' Automatic timeout retry limit reached; review the retained draft before resuming.'
                else:
                    db.execute('''INSERT INTO task_timeout_retries(project_id,task_id,attempts) VALUES (?,?,1)
                                  ON CONFLICT(project_id,task_id) DO UPDATE SET attempts=attempts+1''', (pid, task_id))
            elif outcome == 'completed':
                self._record_path(lease)
                current = self._claim_info(db, lease)
                if isinstance(evidence, dict) and evidence.get('independent_review'):
                    if current['work_options'].get('phase') != 'working_phase_2' or task_id != 'integrated-build':
                        raise CoordinatorError('Automated build acceptance requires an integrated Phase 2 lease.')
                if isinstance(evidence, dict) and evidence.get('kind') == 'verified_public_target' and current['work_options'].get('phase') != (current['task']['verification'] or {}).get('phase'):
                    raise CoordinatorError('The public milestone is outside this worker’s approved phase.')
                if isinstance(evidence, dict) and evidence.get('kind') == 'verified_adaptive_milestone' and current['work_options'].get('phase') != (current['task']['verification'] or {}).get('phase'):
                    raise CoordinatorError('The adaptive milestone is outside this worker’s approved phase.')
                verified = self._verify_evidence(pid, evidence, current['task'])
            elif outcome == 'blocked' and evidence is not None:
                task = self._claim_info(db, lease)['task']
                if not task.get('verification') or task['verification'].get('kind') != 'development':
                    raise CoordinatorError('Only development candidates can be saved for review')
                verified = self._verify_evidence(pid, evidence)
                if Path(verified['path']).name != 'verified-development.json':
                    raise CoordinatorError('Invalid development candidate checkpoint')
            elif outcome == 'waiting':
                raise CoordinatorError('Use request_human to save a specific waiting request')
            now = time.time()
            db.execute('UPDATE tasks SET status=?,checkpoint=?,evidence=?,updated_at=? WHERE project_id=? AND id=?',
                       (status, summary, _json(verified) if verified else None, now, pid, task_id))
            db.execute('DELETE FROM leases WHERE token=?', (lease_token,))
            db.execute('UPDATE workers SET heartbeat_at=?,session_ref=COALESCE(?,session_ref),last_error=? WHERE id=?',
                       (now, session_ref, summary if status in {'blocked', 'reconcile'} else None, worker_id))
            if outcome == 'paused':
                db.execute("UPDATE workers SET state='paused' WHERE id=?", (worker_id,))
            self._log(db, status, summary, project_id=pid, worker_id=worker_id)
            return self._task(db.execute('SELECT * FROM tasks WHERE project_id=? AND id=?', (pid, task_id)).fetchone())

    def advance_integrated_build(self, project_id):
        """Reconcile a verified local build into Phase 3 exactly once.

        The canonical phase receipt is also the recovery marker if the process
        exits after writing project.md but before committing the SQLite archive.
        """
        from .project_lifecycle import set_phase, project_phase
        from .project_update import validate_verified_research
        from .integrated_build import validate_review_receipt
        records, _ = self._catalog()
        record = records.get(project_id)
        if not record:
            raise CoordinatorError('The project no longer exists.')
        path = _safe_path(self.niches, self.portfolio / record['path'])
        with self._database(write=True) as db:
            control = self._control(db)
            if control['stopped'] or control['emergency']:
                return False
            if db.execute('SELECT 1 FROM leases WHERE project_id=?', (project_id,)).fetchone() or self._unreconciled_effect(db, project_id):
                return False
            rows = self._tasks(db, project_id)
            if len(rows) != 1 or rows[0]['id'] != 'integrated-build' or rows[0]['status'] != 'completed':
                return False
            task = self._task(rows[0])
            evidence = task['evidence'] or {}
            if not evidence.get('independent_review'):
                return False
            review = validate_review_receipt(Path(evidence['path']), evidence['sha256'], project_id,
                                             evidence['independent_review'])
            marker = 'Integrated Phase 2: independently reviewed, executable tests passed, candidate SHA-256 ' + evidence['sha256']
            raw = path.read_bytes()
            meta, body = build_browser.parse_project(raw.decode('utf-8'), str(path))
            phase = project_phase(meta)
            if phase == 'working_phase_2':
                validate_verified_research(meta, meta, body)
                if not self._evidence_valid(project_id, rows[0]):
                    raise CoordinatorError('The integrated build changed after verification.')
                set_phase(self.repo, path, 'working_phase_3', actor='codex', evidence=marker,
                          expected_sha256=review['record_sha256'])
            elif not (phase == 'working_phase_3' and any(
                    isinstance(item, dict) and item.get('from') == 'working_phase_2'
                    and item.get('to') == 'working_phase_3' and item.get('evidence') == marker
                    for item in meta.get('phase_history', []))):
                return False
            self._log(db, 'verified_phase_2', _json(task), project_id=project_id)
            db.execute('DELETE FROM tasks WHERE project_id=? AND id=?', (project_id, task['id']))
            db.execute('DELETE FROM task_timeout_retries WHERE project_id=? AND task_id=?', (project_id, task['id']))
            return True

    def advance_public_phase(self, project_id):
        """Advance only when every exact approved public target has valid evidence."""
        from .public_execution import PHASE_KEYS, validate_targets, read_receipt
        from .project_lifecycle import set_phase, project_phase
        from business_portfolio.tools.income_models import PRODUCT, income_model
        records, _ = self._catalog()
        record = records.get(project_id)
        if not record:
            return False
        path = _safe_path(self.niches, self.portfolio / record['path'])
        meta, _ = build_browser.parse_project(path.read_text(encoding='utf-8'), str(path))
        phase = project_phase(meta)
        if phase not in PHASE_KEYS or income_model(meta) != PRODUCT or not meta.get('execution_targets'):
            return False
        targets = validate_targets(meta['execution_targets'])
        with self._database(write=True) as db:
            control = self._control(db)
            if control['stopped'] or control['emergency'] or self._unreconciled_effect(db, project_id):
                return False
            if db.execute('SELECT 1 FROM leases WHERE project_id=?', (project_id,)).fetchone():
                return False
            rows = self._tasks(db, project_id)
            tasks = [self._task(row) for row in rows]
            # Recover an interrupted Phase 3 archive from the exact canonical evidence marker.
            if phase == 'working_phase_4' and tasks and all(
                    (t.get('verification') or {}).get('phase') == 'working_phase_3' for t in tasks):
                old = meta.get('verified_public_results', {}).get('release', [])
                if old and [t['evidence']['sha256'] for t in tasks if t['evidence']] == [r['sha256'] for r in old]:
                    for task in tasks:
                        self._log(db, 'prior_checkpoint', _json(task), project_id=project_id)
                    db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                    return True
                return False
            expected = targets[PHASE_KEYS[phase]]
            if len(tasks) != len(expected) or any(row['status'] != 'completed' for row in rows):
                return False
            evidence = []
            for row, task, target in zip(rows, tasks, expected):
                rule = task.get('verification') or {}
                if rule.get('kind') != 'public_target' or rule.get('target') != target or rule.get('phase') != phase:
                    return False
                if not self._evidence_valid(project_id, row):
                    return False
                receipt = read_receipt(task['evidence']['path'], project_id, task)
                evidence.append(dict(platform=target['platform'], url=receipt['url'],
                                     sha256=task['evidence']['sha256'], checked_at=receipt['checked_at']))
            marker = 'Independently verified all ' + PHASE_KEYS[phase] + ' targets: ' + '; '.join(
                r['platform'] + ' ' + r['url'] for r in evidence)
            if phase == 'working_phase_3':
                set_phase(self.repo, path, 'working_phase_4', actor='codex', evidence=marker,
                          expected_sha256=record['content_sha256'], verified_public_results=evidence)
                for task in tasks:
                    self._log(db, 'prior_checkpoint', _json(task), project_id=project_id)
                db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                return True
            release = meta.get('verified_public_results', {}).get('release', [])
            if [r.get('platform') for r in release] != [t['platform'] for t in targets['release']]:
                raise CoordinatorError('Complete independently verified release targets before finishing marketing.')
        # Account-owned completion writes the account database. Never hold a
        # second SQLite write transaction across that operation. All tasks are
        # completed, so no claim can run; the canonical record CAS prevents replay.
        from .accounts import Accounts
        set_phase(self.repo, path, 'complete', actor='codex', evidence=marker,
                  description=meta['title'], sale_urls=[r['url'] for r in release],
                  marketing_urls=[r['url'] for r in evidence], accounts=Accounts(self),
                  expected_sha256=record['content_sha256'], verified_public_results=evidence)
        return True

    def advance_adaptive_phase(self, project_id):
        from .adaptive_plan import PHASES, plans_for, published_manifest
        from .adaptive_execution import read_receipt, artifact_root, manifest
        from .project_lifecycle import set_phase, project_phase
        from .project_update import validate_verified_research
        from business_portfolio.tools.income_models import PRODUCT, income_model
        from .delivery_verification import digest
        records, _ = self._catalog()
        record = records.get(project_id)
        if not record:
            return False
        path = _safe_path(self.niches, self.portfolio / record['path'])
        meta, body = build_browser.parse_project(path.read_text(encoding='utf-8'), str(path))
        phase = project_phase(meta)
        if phase not in PHASES or not meta.get('phase_plan'):
            return False
        validate_verified_research(meta, meta, body)
        with self._database(write=True) as db:
            control = self._control(db)
            if control['stopped'] or control['emergency'] or self._unreconciled_effect(db, project_id):
                return False
            if db.execute('SELECT 1 FROM leases WHERE project_id=?', (project_id,)).fetchone():
                return False
            rows = self._tasks(db, project_id)
            tasks = [self._task(row) for row in rows]
            if not tasks or any((task.get('verification') or {}).get('kind') != 'adaptive' for task in tasks):
                return False
            prior_phase = tasks[0]['verification']['phase']
            if prior_phase != phase:
                old = meta.get('verified_adaptive_results', {}).get(prior_phase, [])
                if (old and all(t['status']=='completed' and t.get('evidence') for t in tasks)
                        and [t['evidence']['sha256'] for t in tasks] == [r['sha256'] for r in old]):
                    for task in tasks:
                        self._log(db, 'prior_checkpoint', _json(task), project_id=project_id)
                    db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                    return True
                return False
            plans = plans_for(meta, phase, record['content_sha256'])
            if len(tasks) != len(plans) or any(row['status'] != 'completed' for row in rows):
                return False
            result = []
            for row, task, plan in zip(rows, tasks, plans):
                if (task['id'] != plan['id'] or task['verification'] != plan['verification']
                        or not self._evidence_valid(project_id, row)):
                    return False
                receipt = read_receipt(self, task['evidence']['path'], project_id, task)
                item = dict(id=task['id'], sha256=task['evidence']['sha256'],
                            manifest=receipt['outputs'], kind=receipt['spec']['kind'])
                if receipt['spec']['kind'] == 'delivery' and receipt['spec']['target']['mode'] == 'public':
                    item['url'] = receipt['delivery']['url']
                result.append(item)
            known = published_manifest(meta, phase)
            if known != manifest(artifact_root(self, project_id), known):
                raise CoordinatorError('A prior verified phase artifact changed.')
            marker = 'Verified adaptive milestones for ' + phase + ' — receipt digest ' + digest(result)
            if phase != PHASES[-1]:
                set_phase(self.repo, path, PHASES[PHASES.index(phase)+1], actor='codex', evidence=marker,
                          expected_sha256=record['content_sha256'], verified_adaptive_results=result)
                for task in tasks:
                    self._log(db, 'prior_checkpoint', _json(task), project_id=project_id)
                db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
                return True
            prior = meta.get('verified_adaptive_results', {})
            if any(not prior.get(key) for key in PHASES[:2]):
                raise CoordinatorError('The previous adaptive phases have not been verified.')
        # Final account consolidation writes its own transaction. No SQLite
        # writer is held. The canonical record CAS protects against replay.
        from .accounts import Accounts
        from .project_lifecycle import _atomic_text
        from portfolio_autopilot.codex_relay.config import safe_path
        release = [item['url'] for item in prior[PHASES[1]] if item.get('url')]
        marketing = [item['url'] for item in result if item.get('url')]
        outcome = None
        if income_model(meta) != PRODUCT:
            # Public record contains only the non-sensitive evidence IDs/hashes;
            # actual private deliverables and receipts stay outside Git.
            summary = '# Verified initial execution and review\n\n' + (
                'Local-only approved scope; no external execution or financial result is claimed.\n\n'
                if meta['phase_plan']['scope'] == 'local' else
                'Approved initial execution and review verified. Future income is not established.\n\n')
            for key, items in {**prior, phase:result}.items():
                summary += key + '\n' + '\n'.join(item['id'] + ' — ' + item['sha256'] for item in items) + '\n\n'
            outcome = 'work/integrated-outcome-' + digest(result)[:16] + '.md'
            target = safe_path(path.parent, outcome)
            if target.exists() and target.read_text(encoding='utf-8') != summary:
                raise CoordinatorError('A retained outcome evidence file has changed.')
            if not target.exists():
                _atomic_text(target, summary)
        set_phase(self.repo, path, 'complete', actor='codex', evidence=marker,
                  description=meta['title'], sale_urls=release, marketing_urls=marketing,
                  outcome_evidence=outcome, accounts=Accounts(self),
                  expected_sha256=record['content_sha256'], verified_adaptive_results=result)
        return True

    @staticmethod
    def _request(row):
        request = dict(row)
        request['after'] = request.pop('after_action')
        return request

    def next_approval(self, exclude=()):
        with self._database() as db:
            rows = db.execute("""SELECT * FROM requests WHERE kind='approval' AND status='pending'
                AND expires_at>? ORDER BY created_at""", (time.time(),))
            return next((self._request(row) for row in rows if row['id'] not in exclude), None)

    def request_human(self, worker_id, lease_token, *, action, reason, scope, cost_cad=0,
                      consequences='', after='', kind='approval', ttl_seconds=3600, _upload_binding=None):
        action = _text(action, 'requested action', 500)
        reason = _text(reason, 'request reason')
        scope = _text(scope, 'exact scope')
        consequences = _text(consequences, 'consequences', empty=True)
        after = _text(after, 'follow-up', empty=True)
        if kind not in {'approval', 'manual', 'login'}:
            raise CoordinatorError('Unknown request kind')
        if type(cost_cad) not in (int, float) or not math.isfinite(cost_cad) or cost_cad < 0:
            raise CoordinatorError('Invalid request cost')
        if kind != 'approval' and cost_cad:
            raise CoordinatorError('A manual or login request cannot authorize spending')
        if type(ttl_seconds) not in (int, float) or not 1 <= ttl_seconds <= 86400:
            raise CoordinatorError('Requests must expire within 24 hours')
        with self._database(write=True) as db:
            lease = self._lease(db, worker_id, lease_token)
            self._record_path(lease)
            pid, task_id = lease['project_id'], lease['task_id']
            now = time.time()
            existing = db.execute("""SELECT * FROM requests WHERE project_id=? AND task_id=?
                  AND record_sha256=? AND action=? AND scope=? AND cost_cad=? AND kind=?
                  AND status IN ('approved','manual_completed') AND expires_at>?""",
                                  (pid, task_id, lease['record_sha256'], action, scope, cost_cad, kind, now)).fetchone()
            if existing and _upload_binding is None:
                return self._request(existing)
            request_id = uuid4().hex
            db.execute("""INSERT INTO requests(id,project_id,task_id,worker_id,kind,action,reason,scope,
                   cost_cad,consequences,after_action,record_sha256,status,created_at,expires_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?)""",
                       (request_id, pid, task_id, worker_id, kind, action, reason, scope, cost_cad,
                        consequences, after, lease['record_sha256'], now, now + ttl_seconds))
            if _upload_binding is not None:
                db.execute('INSERT INTO worker_upload_proposals VALUES (?,?)', (request_id, _json(_upload_binding)))
            db.execute("UPDATE tasks SET status='waiting',checkpoint=?,updated_at=? WHERE project_id=? AND id=?",
                       (reason, now, pid, task_id))
            db.execute('DELETE FROM leases WHERE token=?', (lease_token,))
            self._log(db, 'human_request', request_id, project_id=pid, worker_id=worker_id)
            return self._request(db.execute('SELECT * FROM requests WHERE id=?', (request_id,)).fetchone())

    def resolve_request(self, request_id, decision):
        """Host owner control. A decision queues verification of the saved scope."""
        states = {'approve': 'approved', 'deny': 'denied', 'complete': 'manual_completed', 'later': 'deferred',
                  'revoke': 'revoked'}
        if decision not in states:
            raise CoordinatorError('Unknown request decision')
        records = self._catalog()[0] if decision in {'approve', 'complete'} else {}
        with self._database(write=True) as db:
            self._expire(db)
            row = db.execute('SELECT * FROM requests WHERE id=?', (request_id,)).fetchone()
            available = {'approved', 'manual_completed'} if decision == 'revoke' else {'pending', 'deferred'}
            if row is None or row['status'] not in available or row['expires_at'] <= time.time():
                raise CoordinatorError('This request is no longer available')
            if decision in {'approve', 'complete'}:
                control = self._control(db)
                if control['mode'] != 'human' or control['stopped'] or control['emergency']:
                    raise CoordinatorError('Resume in Human Available mode before resolving this request')
                if (decision == 'approve') != (row['kind'] == 'approval'):
                    raise CoordinatorError('Use the matching approval or manual-completion action')
                record = records.get(row['project_id'])
                if (record is None or _digest(_safe_path(self.niches, self.portfolio / record['path'])) != row['record_sha256']):
                    raise CoordinatorError('The project changed while waiting. Review this request again.')
            now = time.time()
            db.execute('UPDATE requests SET status=?,decision=? WHERE id=?', (states[decision], decision, request_id))
            if decision in {'approve', 'complete', 'deny'}:
                status = 'blocked' if decision == 'deny' else 'queued'
                summary = ('The owner declined this request.' if decision == 'deny' else
                           'The owner responded. Verify the result and exact scope before continuing.')
                db.execute("UPDATE tasks SET status=?,checkpoint=?,updated_at=? WHERE project_id=? AND id=? AND status='waiting'",
                           (status, summary, now, row['project_id'], row['task_id']))
            self._log(db, 'human_' + decision, request_id, project_id=row['project_id'], worker_id=row['worker_id'])
            return self._request(db.execute('SELECT * FROM requests WHERE id=?', (request_id,)).fetchone())

    def begin_effect(self, worker_id, lease_token, *, approval_id, dedup_key, action, scope, cost_cad=0,
                     _retry_of=None):
        """Reserve one exact owner-approved effect before the host dispatches it.

        Reservations start uncertain. An interruption never makes them eligible
        for replay. The authoritative external integration must still check its
        permissions and the provider state, then reconcile this reservation.
        """
        dedup_key = _text(dedup_key, 'effect identity', 300)
        action = _text(action, 'action', 500)
        scope = _text(scope, 'scope')
        if type(cost_cad) not in (int, float) or not math.isfinite(cost_cad) or cost_cad < 0:
            raise CoordinatorError('Invalid effect cost')
        with self._database(write=True) as db:
            lease = self._lease(db, worker_id, lease_token)
            self._record_path(lease)
            pid, task_id = lease['project_id'], lease['task_id']
            if self._control(db)['mode'] != 'human':
                raise CoordinatorError('An external effect requires Human Available mode')
            if _retry_of is not None:
                prior_effect = db.execute("""SELECT e.* FROM effects e JOIN effect_reviews r ON r.effect_id=e.id
                    WHERE e.id=? AND e.project_id=? AND e.task_id=? AND e.state='failed_verified'""",
                                          (_retry_of, pid, task_id)).fetchone()
                binding = db.execute('SELECT binding FROM worker_upload_proposals WHERE request_id=?',
                                     (approval_id,)).fetchone()
                if (not prior_effect or not binding or json.loads(binding['binding']).get('retry_of') != _retry_of
                        or tuple(prior_effect[key] for key in ('action', 'scope', 'cost_cad')) != (action, scope, cost_cad)):
                    raise CoordinatorError('A retry requires a verified failure and fresh approval for the exact action.')
                dedup_key += ':' + _retry_of
            prior = db.execute('SELECT state FROM effects WHERE project_id=? AND dedup_key=?', (pid, dedup_key)).fetchone()
            if prior is not None or self._unreconciled_effect(db, pid):
                raise CoordinatorError('An earlier effect must be reconciled and cannot be replayed')
            row = db.execute("SELECT * FROM requests WHERE id=? AND status='approved' AND expires_at>?",
                             (approval_id, time.time())).fetchone()
            expected = (pid, task_id, 'approval', lease['record_sha256'], action, scope, cost_cad)
            if row is None or tuple(row[k] for k in ('project_id','task_id','kind','record_sha256','action','scope','cost_cad')) != expected:
                raise CoordinatorError('No valid owner approval for this exact effect')
            now = time.time()
            effect_id = uuid4().hex
            db.execute("INSERT INTO effects VALUES (?,?,?,?,?,?,?,?,'uncertain',NULL,?,?)",
                       (effect_id, pid, task_id, approval_id, dedup_key, action, scope, cost_cad, now, now))
            db.execute("UPDATE requests SET status='consumed' WHERE id=?", (approval_id,))
            self._log(db, 'effect_reserved', effect_id, project_id=pid, worker_id=worker_id)
            return dict(db.execute('SELECT * FROM effects WHERE id=?', (effect_id,)).fetchone())

    def reconcile_effect(self, effect_id, *, status, evidence):
        """Record trusted provider read-back. No provider request is made here."""
        if status not in {'verified', 'failed_verified'}:
            raise CoordinatorError('Use a verified provider outcome')
        evidence = _text(evidence, 'provider verification', 6000)
        with self._database(write=True) as db:
            row = db.execute("SELECT * FROM effects WHERE id=? AND state='uncertain'", (effect_id,)).fetchone()
            if row is None:
                raise CoordinatorError('No uncertain effect with that identity')
            db.execute('UPDATE effects SET state=?,evidence=?,updated_at=? WHERE id=?',
                       (status, evidence, time.time(), effect_id))
            self._log(db, 'effect_' + status, effect_id, project_id=row['project_id'])
            return dict(db.execute('SELECT * FROM effects WHERE id=?', (effect_id,)).fetchone())

    def review_effect(self, project_id, effect_id, *, status, note, request_retry=False):
        """Record the owner's provider check and release the task in one transaction."""
        summaries = {
            'verified': 'The owner checked the external provider and confirmed the approved action took effect.',
            'failed_verified': 'The owner checked the external provider and confirmed the approved action did not take effect.',
        }
        if status not in summaries:
            raise CoordinatorError('Choose the outcome you verified on the website.')
        if type(request_retry) is not bool or (request_retry and status != 'failed_verified'):
            raise CoordinatorError('A retry is available only after a verified failure.')
        note = _text(note, 'verification note', 2000)
        with self._database(write=True) as db:
            self._expire(db)
            if self._control(db)['mode'] != 'human':
                raise CoordinatorError('Use Human Available mode to record the external result.')
            effect = db.execute("""SELECT * FROM effects WHERE id=? AND project_id=?
                AND state='uncertain'""", (effect_id, project_id)).fetchone()
            if not effect:
                raise CoordinatorError('This project’s external action is no longer awaiting review.')
            if db.execute('SELECT 1 FROM leases WHERE project_id=?', (project_id,)).fetchone():
                raise CoordinatorError('Wait for the active worker to release this project before recording the result.')
            summary, now = summaries[status], time.time()
            retry_id = None
            if request_retry:
                retry_id = self._request_effect_retry(db, effect, now)
            db.execute('INSERT INTO effect_reviews VALUES (?,?)', (effect_id, note))
            db.execute('UPDATE effects SET state=?,evidence=?,updated_at=? WHERE id=?',
                       (status, summary, now, effect_id))
            requeued = False
            if not self._unreconciled_effect(db, project_id):
                changed = db.execute("""UPDATE tasks SET status=?,
                     checkpoint=? || CASE WHEN checkpoint IS NULL OR checkpoint='' THEN '' ELSE char(10) || checkpoint END,
                     updated_at=?
                     WHERE project_id=? AND id=? AND status IN ('blocked','reconcile')""",
                                     ('waiting' if retry_id else 'queued', summary, now, project_id, effect['task_id']))
                if retry_id and not changed.rowcount:
                    raise CoordinatorError('This task is no longer waiting for recovery.')
                requeued = bool(changed.rowcount) and not retry_id
            self._log(db, 'effect_owner_' + status, effect_id, project_id=project_id)
            return {'requeued': requeued, 'retry_request': retry_id} if retry_id else {'requeued': requeued}

    def _request_effect_retry(self, db, effect, now):
        table = db.execute("SELECT 1 FROM sqlite_master WHERE name='worker_upload_proposals'").fetchone()
        binding = db.execute('SELECT binding FROM worker_upload_proposals WHERE request_id=?',
                             (effect['approval_id'],)).fetchone() if table else None
        if not binding:
            raise CoordinatorError('This action has no saved upload proposal to retry.')
        prior = db.execute('SELECT * FROM requests WHERE id=?', (effect['approval_id'],)).fetchone()
        record = self._catalog()[0].get(effect['project_id'])
        if (not record or _digest(_safe_path(self.niches, self.portfolio / record['path'])) != prior['record_sha256']):
            raise CoordinatorError('The project changed since approval. Ask the worker for a new proposal.')
        ident = uuid4().hex
        db.execute("""INSERT INTO requests(id,project_id,task_id,worker_id,kind,action,reason,scope,
            cost_cad,consequences,after_action,record_sha256,status,created_at,expires_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?)""",
                   (ident, prior['project_id'], prior['task_id'], prior['worker_id'], 'approval', prior['action'],
                    'The owner verified the previous upload failed and requested a fresh approval for the same file.',
                    prior['scope'], prior['cost_cad'], prior['consequences'], prior['after_action'],
                    prior['record_sha256'], now, now + 3600))
        db.execute('INSERT INTO worker_upload_proposals VALUES (?,?)',
                   (ident, _json({**json.loads(binding['binding']), 'retry_of': effect['id']})))
        self._log(db, 'human_request', ident, project_id=prior['project_id'], worker_id=prior['worker_id'])
        return ident

    def reviewed_effects(self, project_id):
        with self._database() as db:
            return [dict(row) for row in db.execute("""SELECT effects.action,effects.scope,effects.state,
                effects.updated_at,effect_reviews.owner_note
                FROM effects JOIN effect_reviews ON effects.id=effect_reviews.effect_id
                WHERE effects.project_id=? ORDER BY effects.updated_at DESC LIMIT 30""", (project_id,))]

    def reconcile_task(self, project_id, task_id, *, note):
        """Release a blocked or interrupted task after an owner reviews its state."""
        note = _text(note, 'reconciliation note')
        with self._database(write=True) as db:
            self._expire(db)
            if self._unreconciled_effect(db, project_id) or db.execute('SELECT 1 FROM leases WHERE project_id=?', (project_id,)).fetchone():
                raise CoordinatorError('Reconcile the external effect and release active work first')
            row = db.execute('SELECT * FROM tasks WHERE project_id=? AND id=?', (project_id, task_id)).fetchone()
            invalid_completion = bool(row and row['status'] == 'completed' and not self._evidence_valid(project_id, row))
            if invalid_completion:
                db.execute("UPDATE tasks SET status='reconcile' WHERE project_id=? AND id=?", (project_id, task_id))
            updated = db.execute("UPDATE tasks SET status='queued',checkpoint=?,updated_at=? WHERE project_id=? AND id=? AND status IN ('blocked','reconcile')",
                                 (note, time.time(), project_id, task_id))
            if updated.rowcount != 1:
                raise CoordinatorError('This task is not waiting for reconciliation')
            db.execute('DELETE FROM task_timeout_retries WHERE project_id=? AND task_id=?', (project_id, task_id))
            self._log(db, 'task_reconciled', note, project_id=project_id)

    def history(self, project_id, *, limit=50):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise CoordinatorError('Invalid history limit')
        with self._database() as db:
            return [dict(row) for row in db.execute('SELECT * FROM history WHERE project_id=? ORDER BY sequence DESC LIMIT ?',
                                                     (project_id, limit))]

    def _project_view(self, record, rows, lease, ready, verified, uncertain):
        tasks = [self._task(row) for row in rows]
        for task, row in zip(tasks, rows):
            task['verified'] = row['status'] == 'completed' and self._evidence_valid(record['id'], row)
            if row['status'] == 'completed' and not task['verified']:
                task['status'] = 'reconcile'
        progress = None
        if rows and not any(row['provisional'] for row in rows):
            achieved = sum(task['weight'] for task in tasks if task['verified'])
            progress = round(100 * achieved / sum(row['weight'] for row in rows), 1)
        checkpoint = max((row for row in rows if row['checkpoint']), key=lambda row: row['updated_at'], default=None)
        from business_portfolio.tools.project_workflow import phase_of
        status = record['work_state']
        if phase_of(record) == 'complete':
            status, progress = 'completed', 100.0
        elif lease:
            status = 'working'
        elif uncertain or any(row['status'] == 'reconcile' for row in rows):
            status = 'blocked'
        elif any(row['status'] == 'waiting' for row in rows):
            status = 'waiting'
        elif verified:
            status = 'completed'
        elif ready:
            status = 'queued'
        elif rows:
            status = ('checkpointed' if all(row['provisional'] and row['status'] == 'completed' for row in rows)
                      and tasks[0]['verified'] else 'blocked')
        elif self._canonical_eligible(record):
            status = 'blocked'
        active = next((task for task in tasks if lease and task['id'] == lease['task_id']), None)
        return {**record, 'project_id': record['id'], 'record_path': 'business_portfolio/' + record['path'],
                'status': status, 'worker_id': lease['worker_id'] if lease else None, 'current_task': active,
                'progress_pct': progress, 'checkpoint': checkpoint['checkpoint'] if checkpoint else None,
                'milestones': tasks, 'eligible': ready and lease is None}

    def snapshot(self, folder=None):
        selected = self._folder(folder)
        records, niches = self._catalog()
        with self._database(write=True) as db:
            self._expire(db)
            control = self._control(db)
            leases = {row['project_id']: row for row in db.execute('SELECT * FROM leases')}
            worker_leases = {row['worker_id']: row for row in leases.values()}
            tasks_by_id = self._tasks_by_id(db)
            started = dict(db.execute('SELECT project_id,first_claimed_at FROM project_worker_starts').fetchall())
            verified = self._verified_projects(tasks_by_id)
            uncertain = {}
            for row in db.execute("""SELECT effects.id,project_id,task_id,action,scope,cost_cad,created_at,
                worker_upload_proposals.request_id IS NOT NULL AS can_request_retry
                FROM effects LEFT JOIN worker_upload_proposals ON effects.approval_id=worker_upload_proposals.request_id
                WHERE state='uncertain' ORDER BY created_at"""):
                uncertain.setdefault(row['project_id'], []).append(dict(row))
            reviewed = {row[0] for row in db.execute("""SELECT DISTINCT project_id FROM effects
                JOIN effect_reviews ON effects.id=effect_reviews.effect_id""")}
            requests = [self._request(row) for row in db.execute("SELECT * FROM requests WHERE status IN ('pending','deferred') ORDER BY created_at")]
            waiting = {row['worker_id'] for row in requests}
            targets = dict(db.execute('SELECT worker_id, project_id FROM worker_targets').fetchall())
            workers = []
            for row in db.execute('SELECT * FROM workers ORDER BY heartbeat_at DESC'):
                lease = worker_leases.get(row['id'])
                status = row['state'] if row['state'] != 'running' else ('working' if lease else
                         'waiting' if row['id'] in waiting else 'idle')
                workers.append({**dict(row), 'status': status, 'project_id': lease['project_id'] if lease else None,
                                'task_id': lease['task_id'] if lease else None,
                                'target_project_id': targets.get(row['id'])})
            projects = []
            for pid, record in records.items():
                if not PurePosixPath('business_portfolio/' + record['path']).is_relative_to(selected):
                    continue
                rows = tasks_by_id.get(pid, [])
                ready = (self._canonical_eligible(record) and self._project_dependencies(record, records, verified)
                         and pid not in uncertain and not any(row['status'] == 'reconcile' for row in rows)
                         and (not rows or self._ready_task(record, rows) is not None))
                projects.append(self._project_view(record, rows, leases.get(pid), ready, pid in verified, pid in uncertain))
                projects[-1]['first_worker_claimed_at'] = started.get(pid)
                projects[-1]['uncertain_effects'] = uncertain.get(pid, [])
                projects[-1]['has_effect_reviews'] = pid in reviewed
                if control['stopped']:
                    projects[-1]['eligible'] = False
            completed = sum(p['status'] == 'completed' for p in projects)
            counts = {'total': len(projects), 'eligible': sum(p['eligible'] for p in projects),
                      'active': sum(p['status'] == 'working' for p in projects), 'completed': completed,
                      'blocked': sum(p['status'] in {'blocked', 'waiting', 'needs_reconciliation'} for p in projects),
                      'remaining': sum(p['status'] in {'queued','working','waiting','blocked','needs_reconciliation'} for p in projects)}
            return {**control, 'folder': selected, 'projects': projects, 'workers': workers,
                    'requests': requests, 'counts': counts, 'niches': niches}
