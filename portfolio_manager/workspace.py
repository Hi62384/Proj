"""Persistent chat contexts backed by the coordinator database."""
import hashlib
import hmac
from pathlib import Path
import re
import secrets

from business_portfolio.tools.build_browser import linked_input


MOVED_NICHE_CATEGORIES = {
    'game-development-marketplaces': 'digital-products',
    'advanced-online-products-and-software': 'software',
    'platform-specific-apps-and-extensions': 'software',
    'usage-based-apis': 'apis',
    'marketplace-hosted-automations': 'automation',
    'online-content-and-media': 'digital-content',
    'specialized-data-and-intelligence-services': 'data-and-intelligence',
    'ai-assisted-freelancing': 'services',
    'online-games-and-virtual-economies': 'gaming',
    'advertising-supported-utility-websites': 'advertising',
    'affiliate-and-referral-businesses': 'affiliate-marketing',
}

MOVED_NICHE_PATHS = {
    'advertising': 'digital-content/blogs-newsletters-and-websites',
    'advertising/advertising-supported-utility-websites':
        'digital-content/blogs-newsletters-and-websites/advertising-supported-utility-websites',
    'affiliate-marketing': 'digital-content/online-content-and-media',
    'affiliate-marketing/affiliate-and-referral-businesses':
        'digital-content/online-content-and-media/affiliate-and-referral-businesses',
    'apis': 'digital-products/data-products-and-apis',
    'apis/usage-based-apis': 'digital-products/data-products-and-apis/usage-based-apis',
    'automation': 'digital-products/automation-products-and-templates',
    'automation/marketplace-hosted-automations':
        'digital-products/automation-products-and-templates/marketplace-hosted-automations',
    'data-and-intelligence': 'services/research-and-data-services',
    'data-and-intelligence/specialized-data-and-intelligence-services':
        'services/research-and-data-services',
    'gaming': 'digital-products/games-and-interactive-products',
    'gaming/online-games-and-virtual-economies':
        'digital-products/games-and-interactive-products/online-games-and-virtual-economies',
    'lead-generation': 'services/lead-generation-services',
    'licensing-and-royalties': 'digital-products/licensing-and-royalties',
    'software': 'digital-products/software-apps-and-extensions',
    'software/advanced-online-products-and-software':
        'digital-products/software-apps-and-extensions/advanced-online-products-and-software',
    'software/platform-specific-apps-and-extensions':
        'digital-products/software-apps-and-extensions/platform-specific-apps-and-extensions',
}


def context_path(repo, value):
    if not isinstance(value, (str, Path)) or len(str(value)) > 1000:
        raise ValueError('Choose a repository file or folder.')
    original_root = Path(repo).absolute()
    repo = original_root.resolve(strict=True)
    path = Path(value)
    # Match the caller's trusted repository anchor before resolving its spelling
    # (e.g. Windows 8.3 paths). Do not resolve the untrusted child: link and
    # excluded-component checks below must inspect its original components.
    if path.is_absolute() and path.is_relative_to(original_root):
        candidate = repo / path.relative_to(original_root)
    else:
        candidate = path if path.is_absolute() else repo / path
    if not candidate.is_relative_to(repo):
        raise ValueError('Choose a file or folder inside this repository.')
    relative = candidate.relative_to(repo)
    for part in relative.parts:
        name = part.lower()
        if (part.startswith('.') or ':' in part or name in {
            'private', 'outputs', 'node_modules', '__pycache__', 'credentials',
            'auth.json', 'secrets', 'secret', 'venv', 'id_rsa', 'id_ed25519',
        } or name.endswith(('.sqlite', '.sqlite3', '.pem', '.key', '.pfx'))):
            raise ValueError('This location is excluded from the workspace explorer.')
    for path in (candidate, *candidate.parents):
        if linked_input(path):
            raise ValueError('Linked files and folders are excluded.')
        if path == repo:
            break
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(repo) or not (resolved.is_dir() or resolved.is_file()):
        raise ValueError('Choose an ordinary repository file or folder.')
    return resolved


class ChatWorkspaces:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        with coordinator._database(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS chat_workspaces(
                id TEXT PRIMARY KEY, client TEXT UNIQUE NOT NULL, proof TEXT NOT NULL,
                selection TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0, worker_id TEXT
            )""")
            db.execute('CREATE TABLE IF NOT EXISTS chat_workspace_secret(id INTEGER PRIMARY KEY, secret BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS chat_workspace_detached(client TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS working_projects(project_id TEXT PRIMARY KEY)')

    def working_projects(self):
        with self.coordinator._database() as db:
            return {row['project_id'] for row in db.execute('SELECT project_id FROM working_projects')}

    def set_project_working(self, project_id, working):
        if not isinstance(project_id, str) or not project_id.strip() or type(working) is not bool:
            raise ValueError('A project ID and working status are required.')
        with self.coordinator._database(write=True) as db:
            if working:
                db.execute('INSERT OR IGNORE INTO working_projects(project_id) VALUES (?)', (project_id,))
            else:
                db.execute('DELETE FROM working_projects WHERE project_id=?', (project_id,))

    @staticmethod
    def _public(row):
        return {k: row[k] for k in ('id', 'selection', 'revision', 'worker_id')}

    def _reconcile_moved_selection(self, db, row):
        selection = row['selection']
        from .franchise_tasks import selection_id
        task = selection_id(selection)
        if task:
            retained = db.execute('SELECT account_id,status FROM franchise_tasks WHERE id=?', (task,)).fetchone()
            if retained and retained['status'] == 'absorbed':
                parent = '.' if retained['account_id'].startswith('scope-') else retained['account_id'].replace('-', ':', 1)
                db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?', (parent, row['id']))
                return db.execute('SELECT * FROM chat_workspaces WHERE id=?', (row['id'],)).fetchone()
            return row
        prefix = 'business_portfolio/niches/'
        if not selection.startswith(prefix):
            return row
        old_path = selection[len(prefix):]
        crosswalk = self.coordinator.repo / 'business_portfolio/INCOME_NICHE_MIGRATION.json'
        if not (self.coordinator.repo / selection).exists() and crosswalk.is_file():
            import json
            try:
                manifest = json.loads(context_path(self.coordinator.repo, crosswalk).read_text(encoding='utf-8'))
                candidate = self._migrated_income_selection(manifest, old_path, prefix)
                if candidate:
                    candidate = context_path(self.coordinator.repo, candidate).relative_to(self.coordinator.repo).as_posix()
                    db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?',
                               (candidate, row['id']))
                    return db.execute('SELECT * FROM chat_workspaces WHERE id=?', (row['id'],)).fetchone()
            except (ValueError, OSError, KeyError, TypeError):
                pass
        # Remove the old projects/ container while keeping this chat attached to
        # the exact same project, including selections inside its work/ folder.
        parts = Path(old_path).parts
        if 'projects' in parts:
            container = parts.index('projects')
            without_container = Path(*parts[:container], *parts[container + 1:])
            flattened = Path(prefix) / without_container
            candidates = [flattened]
            if flattened.suffix.lower() == '.md' and flattened.name != 'project.md':
                candidates.append(flattened.with_suffix('') / 'project.md')
            if not (self.coordinator.repo / selection).exists() or parts[-1] == 'projects':
                for candidate in candidates:
                    try:
                        context_path(self.coordinator.repo, candidate)
                    except (ValueError, OSError):
                        continue
                    db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?',
                               (candidate.as_posix(), row['id']))
                    return db.execute('SELECT * FROM chat_workspaces WHERE id=?', (row['id'],)).fetchone()
        # Existing chat selections survive migration from projects/foo.md to
        # projects/foo/project.md; never silently select a different project.
        if old_path.endswith('.md') and '/projects/' in old_path and not (self.coordinator.repo / selection).exists():
            prior = Path(selection)
            nested = prior.with_suffix('') / 'project.md'
            if (self.coordinator.repo / nested).is_file():
                db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?',
                           (nested.as_posix(), row['id']))
                return db.execute('SELECT * FROM chat_workspaces WHERE id=?', (row['id'],)).fetchone()
        mapped = MOVED_NICHE_PATHS.get(old_path)
        if mapped:
            candidate = prefix + mapped
            repo = self.coordinator.repo
            if not (repo / candidate).exists():
                return row
            db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?',
                       (candidate, row['id']))
            return db.execute('SELECT * FROM chat_workspaces WHERE id=?', (row['id'],)).fetchone()
        slug = old_path.split('/', 1)[0]
        category = MOVED_NICHE_CATEGORIES.get(slug)
        if category is None:
            return row
        candidate = prefix + category + '/' + selection[len(prefix):]
        repo = self.coordinator.repo
        if (repo / selection).exists() or not (repo / candidate).exists():
            return row
        try:
            context_path(repo, candidate)
        except (ValueError, OSError):
            return row
        db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?',
                   (candidate, row['id']))
        return db.execute('SELECT * FROM chat_workspaces WHERE id=?', (row['id'],)).fetchone()

    @staticmethod
    def _create(db, client, proof):
        ident = secrets.token_hex(16)
        selection = 'business_portfolio/niches'
        db.execute('INSERT INTO chat_workspaces(id,client,proof,selection) VALUES(?,?,?,?)',
                   (ident, client, proof, selection))
        return dict(id=ident, selection=selection, revision=0, worker_id=None)

    def reserve_codex_session(self, session_id):
        """Provision through the local SessionStart hook, outside the model-facing catalog."""
        if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', session_id):
            raise ValueError('The Codex hook did not supply a valid session identity.')
        with self.coordinator._database(write=True) as db:
            secret = db.execute('SELECT secret FROM chat_workspace_secret WHERE id=1').fetchone()
            if secret is None:
                key_material = secrets.token_bytes(32)
                db.execute('INSERT INTO chat_workspace_secret(id,secret) VALUES(1,?)', (key_material,))
            else:
                key_material = secret['secret']
            key = hmac.digest(key_material, session_id.encode('ascii'), 'sha256').hex()
            proof = hashlib.sha256(key.encode()).hexdigest()
            row = db.execute('SELECT * FROM chat_workspaces WHERE proof=?', (proof,)).fetchone()
            workspace = self._public(row) if row else self._create(db, 'unbound:' + proof, proof)
            return {**workspace, 'reconnect_key': key}

    def attach(self, client, key=None, *, active_clients=()):
        if not isinstance(client, str) or not re.fullmatch(r'[a-f0-9]{32}', client):
            raise ValueError('A valid authenticated connection is required.')
        with self.coordinator._database(write=True) as db:
            current = db.execute('SELECT * FROM chat_workspaces WHERE client=?', (client,)).fetchone()
            if key is not None:
                if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{64}', key):
                    raise ValueError('Invalid workspace reconnect key.')
                proof = hashlib.sha256(key.encode()).hexdigest()
                row = db.execute('SELECT * FROM chat_workspaces WHERE proof=?', (proof,)).fetchone()
                if not row or (current and current['id'] != row['id']):
                    raise PermissionError('This connection cannot reconnect that workspace.')
                if row['client'] != client and row['client'] in active_clients:
                    raise PermissionError('This workspace is already connected. Close the other connection before reconnecting.')
                if re.fullmatch(r'[a-f0-9]{32}', row['client']) and row['client'] != client:
                    db.execute('INSERT OR IGNORE INTO chat_workspace_detached(client) VALUES(?)', (row['client'],))
                db.execute('UPDATE chat_workspaces SET client=? WHERE id=?', (client, row['id']))
                db.execute('DELETE FROM chat_workspace_detached WHERE client=?', (client,))
                return self._public(self._reconcile_moved_selection(db, row))
            if current:
                return self._public(self._reconcile_moved_selection(db, current))
            if db.execute('SELECT 1 FROM chat_workspace_detached WHERE client=?', (client,)).fetchone():
                raise PermissionError('This connection was disconnected from its workspace. Reconnect using its private key.')
            key = secrets.token_hex(32)
            return {**self._create(db, client, hashlib.sha256(key.encode()).hexdigest()), 'reconnect_key': key}

    def get(self, ident):
        with self.coordinator._database() as db:
            row = db.execute('SELECT * FROM chat_workspaces WHERE id=?', (ident,)).fetchone()
            if not row:
                raise ValueError('Unknown chat workspace.')
            selection = row['selection']
            prefix = 'business_portfolio/niches/'
            slug = selection[len(prefix):].split('/', 1)[0] if selection.startswith(prefix) else ''
            old_path = selection[len(prefix):] if selection.startswith(prefix) else ''
            flatten = 'projects' in Path(old_path).parts and (
                not (self.coordinator.repo / selection).exists() or Path(old_path).name == 'projects')
            migrated_income = bool(slug and not (self.coordinator.repo / selection).exists() and
                                   (self.coordinator.repo / 'business_portfolio/INCOME_NICHE_MIGRATION.json').is_file())
            from .franchise_tasks import selection_id
            task_id = selection_id(selection)
            task = db.execute('SELECT status FROM franchise_tasks WHERE id=?', (task_id,)).fetchone() if task_id else None
            if not (task and task['status'] == 'absorbed') and not migrated_income and not flatten and ((old_path not in MOVED_NICHE_PATHS and slug not in MOVED_NICHE_CATEGORIES) or
                                (self.coordinator.repo / selection).exists()):
                return self._public(row)
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT * FROM chat_workspaces WHERE id=?', (ident,)).fetchone()
            return self._public(self._reconcile_moved_selection(db, row))

    @staticmethod
    def _migrated_income_selection(manifest, old_path, prefix):
        for project in manifest['projects']:
            old, new = (project[key].removeprefix('niches/') for key in ('old_path', 'new_path'))
            if old_path == old:
                return prefix + new
            if old.endswith('/project.md'):
                old_folder, new_folder = old.rsplit('/', 1)[0], new.rsplit('/', 1)[0]
                if old_path == old_folder or old_path.startswith(old_folder + '/'):
                    return prefix + new_folder + old_path[len(old_folder):]
        for niche in manifest['niche_crosswalk']:
            if old_path == niche['old_path']:
                return prefix + niche['new_path']
        return None

    def select(self, ident, selection, revision=None, *, client=None):
        from .private_projects import private_project_id
        from .franchise_tasks import selection_id

        repo = self.coordinator.repo
        account_id = account_selection_id(selection)
        private_id = private_project_id(selection)
        completion = completed_account_selection(selection)
        task = selection_id(selection)
        if (private_id or completion or task) and client is not None:
            raise ValueError('Select private account work in the local Portfolio Manager window.')
        relative = selection if account_id or private_id or completion or task else context_path(repo, selection).relative_to(repo).as_posix()
        with self.coordinator._database(write=True) as db:
            row = db.execute('SELECT * FROM chat_workspaces WHERE id=?', (ident,)).fetchone()
            if not row or (client is not None and client != row['client']):
                raise PermissionError('This connection does not own the workspace.')
            if revision is not None and revision != row['revision']:
                raise ValueError('The selection changed. Refresh it before updating.')
            if account_id:
                table = db.execute("SELECT 1 FROM sqlite_master WHERE name='income_accounts'").fetchone()
                if not table or not db.execute('SELECT 1 FROM income_accounts WHERE id=?', (account_id,)).fetchone():
                    raise ValueError('The ongoing account is unavailable.')
            if private_id:
                table = db.execute("SELECT 1 FROM sqlite_master WHERE name='private_account_projects'").fetchone()
                if not table or not db.execute('SELECT 1 FROM private_account_projects WHERE id=?',
                                               (private_id,)).fetchone():
                    raise ValueError('The private account project is unavailable.')
            if task:
                table = db.execute("SELECT 1 FROM sqlite_master WHERE name='franchise_tasks'").fetchone()
                if not table or not db.execute("SELECT 1 FROM franchise_tasks WHERE id=? AND status!='absorbed'", (task,)).fetchone():
                    raise ValueError('The active franchise task is unavailable.')
            if completion:
                table = db.execute("SELECT 1 FROM sqlite_master WHERE name='income_account_history'").fetchone()
                if not table or not db.execute("""
                    SELECT 1 FROM income_account_history h JOIN income_accounts a ON a.id=h.account_id
                    WHERE h.account_id=? AND h.kind='project_completed' AND json_valid(h.payload)
                          AND json_extract(h.payload, '$.id')=?
                          AND json_extract(h.payload, '$.project_phase')='complete'
                """, completion).fetchone():
                    raise ValueError('The retained franchise completion is unavailable.')
            if relative != row['selection']:
                db.execute('UPDATE chat_workspaces SET selection=?,revision=revision+1 WHERE id=?',
                           (relative, ident))
            return self._public(db.execute('SELECT * FROM chat_workspaces WHERE id=?', (ident,)).fetchone())


    def assign(self, ident, worker_id):
        with self.coordinator._database(write=True) as db:
            db.execute('UPDATE chat_workspaces SET worker_id=?,revision=revision+1 WHERE id=?',
                       (worker_id, ident))


def account_selection_id(selection):
    if isinstance(selection, str) and re.fullmatch(r'account:[0-9a-f]{32}', selection):
        return selection.replace(':', '-', 1)


def completed_account_selection(selection):
    """Parse a local-only retained franchise project reference."""
    if isinstance(selection, str):
        match = re.fullmatch(r'completed-project:([0-9a-f]{32}):([A-Z][A-Z0-9_-]*-[0-9]{3,})', selection)
        if match:
            return 'account-' + match.group(1), match.group(2)
    return None
