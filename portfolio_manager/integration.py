"""Owner-controlled integration over the existing authenticated Windows pipe."""
from pathlib import Path
import os
import secrets
import threading
from .workspace import ChatWorkspaces, account_selection_id, completed_account_selection, context_path
from business_portfolio.tools.build_browser import project_record_path, project_niche_folder


OPERATIONS = {
    'portfolio_open': 'Show this chat’s Portfolio Manager window. If the chat knows which portfolio project it is working on, pass project_id or its canonical record path so the project is selected and revealed in the tree. If unknown, omit both to preserve the current selection.',
    'portfolio_context': 'Read the selected file or folder, operating mode and bounded portfolio project summary for this chat. Read the complete canonical record and checkpoint before resuming a project. Reconnect with the private reconnect key from the original open result when the transport changes.',
    'portfolio_select': 'Change this chat selection with path and optional revision. Accepts repository-relative paths.',
    'portfolio_start_selected': 'Start a background worker for the selected portfolio folder or project record at the owner’s request.',
    'portfolio_stop_selected': 'Stop only the worker assigned to this chat workspace.',
    'portfolio_status': 'Read operating mode, directory counts, and worker status.',
    'portfolio_start_worker': 'Start local work in a niche folder when the owner explicitly requests it.',
    'portfolio_register': 'Register this authorized Codex chat for a niche folder.',
    'portfolio_claim': 'Claim the next eligible project for a registered chat. Optionally provide project_id to claim only that project, within the registered folder.',
    'portfolio_heartbeat': 'Renew a chat project lease while working.',
    'portfolio_checkpoint': 'Save the owned canonical record using its expected content hash and active lease.',
    'portfolio_set_development': 'Set the source folder for the currently claimed development task using its active manual lease and expected record hash. Release the task for supervised background execution after setting the scope.',
    'portfolio_release': 'Release an interrupted or blocked chat assignment with a checkpoint.',
    'portfolio_request_human': 'Save a scoped human request for a claimed chat task.',
}


class ManagerHost:
    def __init__(self, repo, directory):
        from .account_browsers import AccountBrowsers
        from .accounts import Accounts
        from .account_notes import AccountNotes
        from .applications import Applications
        from .account_scheduler import AccountScheduler
        from .coordinator import Coordinator
        from .contracts import Contracts
        from .content_history import ContentHistory
        from .conversations import Conversations
        from .communications import Communications
        from .finances import Finances
        from .graphical import GraphicalWorkers
        from .runner import Supervisor
        from .research import ResearchJobs
        from .resources import ResourceLimits
        from .private_projects import PrivateProjects
        from .private_drafts import PrivateDrafts

        self.repo = Path(repo).resolve()
        from business_portfolio.tools.local_niches import initialize_niches
        initialize_niches(self.repo / 'business_portfolio')
        self.coordinator = Coordinator(self.repo, Path(directory) / 'portfolio-manager' / 'coordinator.sqlite3')
        # Coordinator migrates legacy availability and always uses human mode.
        self.coordinator.recover_controller()
        self.resources = ResourceLimits(self.coordinator)
        self.graphical = GraphicalWorkers(self.coordinator, self.resources)
        self.workspaces = ChatWorkspaces(self.coordinator)
        self.income_accounts = Accounts(self.coordinator)
        self.account_notes = AccountNotes(self.income_accounts)
        self.content_history = ContentHistory(self.income_accounts)
        self.applications = Applications(self.coordinator)
        self.finances = Finances(self.income_accounts)
        self.account_browsers = AccountBrowsers(self.income_accounts, resources=self.resources)
        self.supervisor = Supervisor(self.coordinator, resources=self.resources, finances=self.finances,
                                     account_browsers=self.account_browsers, graphical=self.graphical)
        self.research = ResearchJobs(self.coordinator, resources=self.resources, finances=self.finances)
        self.conversations = Conversations(self.coordinator, self.research._official_turn, resources=self.resources,
                                           native_turn=self.research._conversation_turn, finances=self.finances)
        self.communications = Communications(self.coordinator)
        self.private_projects = PrivateProjects(self.coordinator)
        self.private_drafts = PrivateDrafts(self.private_projects, self.research.private_draft_turn,
                                            resources=self.resources, finances=self.finances)
        self.private_projects.recover_files()
        self.contracts = Contracts(self.private_projects)
        self.schedules = AccountScheduler(self)
        self.workspace_lock = threading.RLock()
        from .project_work import ProjectWork
        self.project_work = ProjectWork(self)
        from .franchise_tasks import FranchiseTasks, FranchiseTaskRunner
        self.franchise_tasks = FranchiseTasks(self.coordinator)
        self.franchise_tasks.recover()
        from .delivery_verification import DeliveryVerifier
        self.delivery_verifier = DeliveryVerifier(self.research, self.account_browsers, self.finances)
        from .adaptive_execution import AdaptiveExecutor
        self.supervisor.adaptive_executor = AdaptiveExecutor(self.coordinator, self.delivery_verifier)
        self.task_runner = FranchiseTaskRunner(self.franchise_tasks, resources=self.resources,
                                               delivery_verifier=self.delivery_verifier, finances=self.finances)

    def get_workspace(self, ident):
        return self.workspaces.get(ident)

    def select(self, ident, path, revision=None):
        with self.workspace_lock:
            return self.workspaces.select(ident, path, revision)

    def workspace(self, client, args, *, active_clients=()):
        with self.workspace_lock:
            row = self.workspaces.attach(client, args.get('reconnect_key'), active_clients=active_clients)
            if 'project_id' in args and 'path' in args:
                raise ValueError('Use either a project ID or a project path, not both.')
            path = self.project_path_for_id(args['project_id']) if 'project_id' in args else args.get('path')
            if path is not None:
                row.update(self.workspaces.select(row['id'], path, args.get('revision'), client=client))
            return row

    def project_path_for_id(self, project_id):
        """Resolve only an exact, unambiguous active project, without scanning work/."""
        from business_portfolio.tools.build_browser import parse_project, walk_index_inputs
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError('Provide a project ID.')
        matches = []
        for path in walk_index_inputs(self.coordinator.niches):
            if not project_record_path(path):
                continue
            path = context_path(self.repo, path)
            meta, _ = parse_project(path.read_text(encoding='utf-8'), str(path))
            if meta.get('id') == project_id.strip():
                matches.append(path.relative_to(self.repo).as_posix())
        if len(matches) != 1:
            raise ValueError('Project ID was not found or is ambiguous; use the exact project record path.')
        return matches[0]

    def context_info(self, workspace):
        from .private_projects import private_project_id
        from .franchise_tasks import selection_id

        if selection_id(workspace['selection']):
            return {'kind': 'private_task', 'notice': 'Review this task in the local Portfolio Manager window.'}
        if completed_account_selection(workspace['selection']):
            return {'kind': 'finished_project', 'notice': 'Review the retained completion in the local Portfolio Manager window.'}
        if private_project_id(workspace['selection']):
            return {'kind': 'private_project', 'notice': 'Review this work in the local Portfolio Manager window.'}
        account_id = account_selection_id(workspace['selection'])
        if account_id:
            if self.applications.is_employment_account(account_id):
                return {'kind': 'employment_account', 'notice': 'Review the private account in Portfolio Manager.'}
            account = self.income_accounts.get(account_id)
            return {'kind': 'account', 'account': account} if account else {'kind': 'missing'}
        try:
            path = context_path(self.repo, workspace['selection'])
        except FileNotFoundError:
            return {'kind': 'missing'}
        data = {'kind': 'folder' if path.is_dir() else 'file'}
        archives = [self.repo / 'business_portfolio' / 'archive' / name / 'niches'
                    for name in ('2026-11-15-legacy', '2026-11-15-taxonomy-view-v1')]
        if path.is_file() and path.parent.name == 'projects' and any(path.is_relative_to(a) for a in archives):
            from business_portfolio.tools.build_browser import parse_project
            meta, _ = parse_project(path.read_text(encoding='utf-8'), str(path))
            data['archived_project'] = {key: meta.get(key) for key in
                ('id', 'title', 'work_state', 'commercial_validation', 'next_action', 'last_reviewed')}
            data['archived_project']['notice'] = ('Preserved historical record. Read the full record and latest '
                'authorized private checkpoint before restoring; do not replay external actions.')
        if path.is_dir() and path.is_relative_to(self.coordinator.niches):
            state = self.coordinator.snapshot(path)
            projects = sorted(state['projects'], key=lambda row: (not row['eligible'], row['id']))
            fields = ('id', 'title', 'status', 'eligible', 'record_path', 'next_action', 'progress_pct', 'worker_id')
            data['portfolio'] = {
                'counts': state['counts'],
                'projects': [{key: row.get(key) for key in fields} for row in projects[:50]],
                'truncated': len(projects) > 50,
            }
        if path.is_file() and project_record_path(path) and path.is_relative_to(self.coordinator.niches):
            state = self.coordinator.snapshot(project_niche_folder(path))
            record = next((row for row in state['projects'] if row['record_path'] == workspace['selection']), None)
            if record:
                data['project'] = {k: record.get(k) for k in
                                   ('id', 'title', 'status', 'eligible', 'record_path', 'content_sha256',
                                    'worker_id', 'checkpoint', 'next_action', 'progress_pct', 'public_results')}
                milestones = record.get('milestones') or []
                milestone_fields = ('id', 'title', 'criteria', 'status', 'verified', 'provisional',
                                    'depends_on', 'checkpoint')
                data['project']['milestones'] = [
                    {key: milestone.get(key) for key in milestone_fields} for milestone in milestones[:50]
                ]
                data['project']['milestones_truncated'] = len(milestones) > 50
                current = record.get('current_task')
                data['project']['current_task'] = (
                    {key: current.get(key) for key in milestone_fields} if current else None
                )
                from business_portfolio.tools.build_browser import parse_project
                from .project_lifecycle import project_phase
                meta, _ = parse_project(path.read_text(encoding='utf-8'), str(path))
                data['project']['project_phase'] = project_phase(meta)
                data['project']['workflow_version'] = 3
                data['project']['stored_workflow_version'] = meta.get('workflow_version', 1)
                data['project']['work_folder'] = (path.parent / 'work').relative_to(self.repo).as_posix() if path.name == 'project.md' else None
        return data

    def start_workspace_worker(self, ident, *, expected_selection=None, expected_revision=None):
        with self.workspace_lock:
            row = self.get_workspace(ident)
            if expected_selection is not None and (
                    row['selection'] != expected_selection or row['revision'] != expected_revision):
                raise ValueError('The selection changed. Select the project or folder again before starting a worker.')
            if row['worker_id'] and self.coordinator.worker(row['worker_id'])['state'] == 'running':
                raise ValueError('This workspace already has a running worker.')
            selection = context_path(self.repo, row['selection'])
            project_id = None
            label = selection.name
            if (selection.is_file() and project_record_path(selection)
                    and selection.is_relative_to(self.coordinator.niches)):
                project = self.context_info(row).get('project')
                if not project:
                    raise ValueError('The selected file is not a recognized portfolio project.')
                project_id = project['id']
                label = project['title'][:120]
                folder = project_niche_folder(selection)
            elif selection.is_dir() and selection.is_relative_to(self.coordinator.niches):
                folder = selection
            else:
                raise ValueError('Select a portfolio folder or project to start a background worker.')
            worker = self.call('portfolio_start_worker', {'folder': str(folder), 'label': label,
                                                          'project_id': project_id})
            try:
                self.workspaces.assign(ident, worker['id'])
            except Exception:
                self.supervisor.stop(worker['id'])
                raise
            return worker

    def prepare_selected_development(self, ident, folder, *, expected_selection, expected_revision):
        """Bind the selected project's next task to a source folder and start it."""
        from .development import DevelopmentScope

        with self.workspace_lock:
            workspace = self.get_workspace(ident)
            if (workspace['selection'] != expected_selection or
                    workspace['revision'] != expected_revision):
                raise ValueError('The selection changed. Select the project again before starting development.')
            if workspace['worker_id'] and self.coordinator.worker(workspace['worker_id'])['state'] == 'running':
                raise ValueError('This workspace already has a running worker.')
            selection = context_path(self.repo, workspace['selection'])
            if not (selection.is_file() and project_record_path(selection)
                    and selection.is_relative_to(self.coordinator.niches)):
                raise ValueError('Select a portfolio project before starting development.')
            project = self.context_info(workspace).get('project')
            if not project:
                raise ValueError('The selected file is not a recognized portfolio project.')
            source = context_path(self.repo, folder)
            if not source.is_dir():
                raise ValueError('Choose a source folder for the selected project.')
            relative = source.relative_to(self.repo).as_posix()
            DevelopmentScope.discover(self.repo, relative)
            worker = self.coordinator.register(project_niche_folder(selection), kind='manual',
                                               label='Prepare development', project_id=project['id'])
            claim = None
            try:
                claim = self.coordinator.claim(worker['id'], project_id=project['id'])
                if not claim:
                    raise ValueError('This project has no eligible task or is already being worked on.')
                self.coordinator.set_development_scope(worker['id'], claim['lease_token'],
                                                       expected_sha256=claim['record_sha256'], folder=relative)
                self.coordinator.finish(worker['id'], claim['lease_token'], outcome='retry',
                                        summary=claim.get('checkpoint') or 'Ready for development.')
                claim = None
            finally:
                try:
                    if claim:
                        self.coordinator.finish(worker['id'], claim['lease_token'], outcome='retry',
                                                summary=claim.get('checkpoint') or 'Development setup was interrupted.')
                finally:
                    self.coordinator.set_worker_state(worker['id'], 'stopped')
            return self.start_workspace_worker(ident)

    def stop_workspace_worker(self, ident):
        with self.workspace_lock:
            worker = self.get_workspace(ident)['worker_id']
            if worker:
                self.supervisor.stop(worker)
            return {'stopped': bool(worker)}

    def review_candidate(self, project_id, task_id):
        from .development import candidate_review
        with self.workspace_lock:
            evidence = self.coordinator.candidate_evidence(project_id, task_id)
            review = candidate_review(self.repo, self.coordinator.db_path.parent,
                                      evidence['path'], evidence['sha256'])
            records, _ = self.coordinator._catalog()
            if not records.get(project_id) or records[project_id]['content_sha256'] != review['record_sha256']:
                raise ValueError('The project record changed. Prepare a new candidate.')
            return review

    def apply_candidate(self, project_id, task_id, expected_sha256):
        from .development import apply_reviewed_candidate, candidate_review
        with self.workspace_lock:
            def apply(evidence):
                if evidence['sha256'] != expected_sha256:
                    raise ValueError('The candidate changed. Review it again.')
                review = candidate_review(self.repo, self.coordinator.db_path.parent,
                                          evidence['path'], expected_sha256)
                records, _ = self.coordinator._catalog()
                if not records.get(project_id) or records[project_id]['content_sha256'] != review['record_sha256']:
                    raise ValueError('The project record changed. Prepare a new candidate.')
                return apply_reviewed_candidate(self.repo, self.coordinator.db_path.parent,
                                                evidence['path'], expected_sha256)
            return self.coordinator.guard_candidate(project_id, task_id, apply)

    def verify_candidate(self, project_id, task_id):
        from portfolio_autopilot.codex_relay.config import Config
        from .applied_verification import verify_applied
        from .development import BubblewrapVerifier
        distribution = Config().wsl_distribution if os.name == 'nt' else None
        verifier = BubblewrapVerifier(distribution)
        evidence = self.coordinator.candidate_evidence(project_id, task_id)
        state = self.coordinator.control()
        if state['stopped'] or state['emergency']:
            raise InterruptedError('Resume Portfolio Manager before verifying changes.')
        cancelled = threading.Event()
        finished = threading.Event()

        def watch_stop():
            while not finished.is_set():
                try:
                    state = self.coordinator.control()
                    if state['stopped'] or state['emergency']:
                        cancelled.set()
                        return
                except Exception:
                    cancelled.set()
                    return
                finished.wait(.1)

        watcher = threading.Thread(target=watch_stop, daemon=True)
        watcher.start()
        try:
            result = verify_applied(self.repo, self.coordinator.db_path.parent,
                                    evidence['path'], evidence['sha256'], verifier, cancelled)
            if cancelled.is_set():
                raise InterruptedError('Verification was cancelled.')
            def confirm(current):
                if cancelled.is_set():
                    raise InterruptedError('Verification was cancelled.')
                if any(current.get(key) != evidence.get(key) for key in ('kind', 'path', 'sha256')):
                    raise ValueError('The candidate changed. Review it again.')
                records, _ = self.coordinator._catalog()
                if not records.get(project_id) or records[project_id]['content_sha256'] != result['record_sha256']:
                    raise ValueError('The project record changed. Prepare a new candidate.')
                return result
            return self.coordinator.record_candidate_check(project_id, task_id, confirm)
        finally:
            finished.set()
            watcher.join(timeout=1)

    def complete_candidate(self, project_id, task_id, *, note):
        """Record the owner's review after the current candidate has passed checks."""
        return self.coordinator.complete_candidate(project_id, task_id, note=note)

    def control(self):
        return self.coordinator.control()

    def stop_workspace_services(self):
        self.schedules.forget_mail()
        self.account_browsers.stop_all()
        self.graphical.stop_all()
        self.communications.stop_all()
        self.research.stop_all()
        self.conversations.stop_all()
        self.private_drafts.stop_all()
        self.task_runner.stop_all()

    def emergency_stop(self):
        self.supervisor.stop_all(emergency=True)
        self.stop_workspace_services()

    def restore(self):
        self.supervisor.restore()

    def close(self):
        self.schedules.close()
        self.account_browsers.close()
        self.graphical.close()
        self.communications.close()
        self.conversations.close()
        self.private_drafts.close()
        self.task_runner.close()
        self.research.close()
        self.supervisor.close()

    def call(self, operation, args):
        if operation == 'portfolio_status':
            state = self.coordinator.snapshot(args.get('folder'))
            # Keep the wire response bounded and leave canonical records on disk.
            workers = [{key: row.get(key) for key in ('label', 'folder', 'kind', 'status', 'project_id', 'task_id')}
                       for row in state['workers'][:100]]
            return {**{key: state[key] for key in ('mode', 'stopped', 'emergency', 'counts')}, 'workers': workers}
        if operation in ('portfolio_start_worker', 'portfolio_register'):
            state = self.control()
            if state['stopped'] or state['emergency']:
                raise PermissionError('Resume Portfolio Manager in its window before starting workers.')
            background = operation == 'portfolio_start_worker'
            worker_key = None if background else secrets.token_hex(32)
            worker = self.coordinator.register(args.get('folder'), kind='background' if background else 'manual',
                                               label=args.get('label'), session_ref=args.get('session_ref'),
                                               worker_key=worker_key, project_id=args.get('project_id'))
            if background:
                try:
                    self.supervisor.start(worker['id'])
                except Exception:
                    self.coordinator.set_worker_state(worker['id'], 'stopped')
                    raise
            return worker if background else {**worker, 'worker_key': worker_key}
        worker = args['worker_id']
        self.coordinator.verify_manual_worker(worker, args.get('worker_key'))
        if operation == 'portfolio_claim':
            return self.coordinator.claim(worker, project_id=args.get('project_id'))
        lease = args['lease_token']
        if operation == 'portfolio_heartbeat':
            return {'active': self.coordinator.heartbeat(worker, lease)}
        if operation == 'portfolio_checkpoint':
            return self.coordinator.apply_checkpoint(worker, lease, expected_sha256=args['expected_sha256'],
                                                     text=args['text'])
        if operation == 'portfolio_set_development':
            return self.coordinator.set_development_scope(worker, lease, expected_sha256=args['expected_sha256'],
                                                          folder=args['folder'])
        if operation == 'portfolio_release':
            outcome = args.get('outcome', 'paused')
            if outcome not in ('paused', 'blocked', 'retry'):
                raise ValueError('Use the supervised verification path to complete a task.')
            return self.coordinator.finish(worker, lease, outcome=outcome, summary=args['summary'])
        if operation == 'portfolio_request_human':
            return self.coordinator.request_human(worker, lease, action=args['action'], reason=args['reason'],
                                                  scope=args['scope'], cost_cad=args.get('cost_cad', 0),
                                                  consequences=args.get('consequences', ''), after=args.get('after', ''),
                                                  kind=args.get('kind', 'approval'))
        raise ValueError('Unknown Portfolio Manager operation.')
