"""Integrated, phase-aware dispatch using the existing supervised execution engine."""
from business_portfolio.tools.build_browser import parse_project, project_niche_folder
from business_portfolio.tools.project_workflow import phase_of
from .project_lifecycle import record_path


class ProjectWork:
    def __init__(self, host):
        self.host = host

    def _project(self, selection):
        path = record_path(self.host.repo, selection)
        meta, _ = parse_project(path.read_text(encoding='utf-8'), str(path))
        if phase_of(meta) == 'complete' or meta.get('privacy') != 'public':
            raise ValueError('Choose an active public project.')
        return path, meta

    def start(self, selection, *, instructions='', model_choice='', effort='', attachments=(),
              budget='100', days=21):
        path, meta = self._project(selection)
        selection = path.relative_to(self.host.repo).as_posix()
        phase = phase_of(meta)
        if phase == 'working_phase_1':
            prior = self.host.research.latest(selection)
            if prior and prior['status'] in {'interrupted', 'failed'} and not instructions and not attachments:
                import json
                if not json.loads(prior['request']).get('discovery'):
                    self.host.research.resume(selection)
                    return 'Resuming independent research.'
            self.host.research.start_project(selection, instructions=instructions, model_choice=model_choice,
                                            effort=effort, attachments=attachments, budget=budget, days=days)
            return 'Research and independent verification queued.'
        coordinator = self.host.coordinator
        with self.host.workspace_lock:
            # Finish a pending verified phase handoff, including recovery after a restart.
            if coordinator.advance_integrated_build(meta['id']):
                return 'Phase 2 verified. Phase 3 is ready; click Resume Work to continue.'
            from business_portfolio.tools.income_models import PRODUCT, income_model
            adaptive = bool(meta.get('phase_plan'))
            # A migrated file may already contain its plan after a crash while
            # the controller's legacy-task archive transaction rolled back.
            prior = self.host.research.latest(selection)
            if prior and prior['status'] in {'interrupted', 'failed'} and meta.get('phase_plan_research_run') == prior['id']:
                import json
                if json.loads(prior['request']).get('plan_upgrade'):
                    self.host.research.resume(selection)
                    return 'Reconciling the saved execution-plan migration.'
            # Old public Phase 4 records cannot finish without independently
            # verified release targets. Migrate rather than fabricating proof.
            targets = meta.get('execution_targets') or {}
            release = meta.get('verified_public_results', {}).get('release', [])
            missing_release = (phase == 'working_phase_4' and
                               (not release or [r.get('platform') for r in release] !=
                                [t['platform'] for t in targets.get('release', [])]))
            needs_plan = (income_model(meta) != PRODUCT or not targets or missing_release
                          or (phase == 'working_phase_2' and path.name != 'project.md'))
            if not adaptive and needs_plan:
                import json
                prior = self.host.research.latest(selection)
                if prior and json.loads(prior['request']).get('plan_upgrade') and prior['status'] in {'failed','interrupted'} and not instructions and not attachments:
                    self.host.research.resume(selection)
                else:
                    self.host.research.start_plan_upgrade(selection,instructions=instructions,budget=budget,days=days,
                                                          model_choice=model_choice,effort=effort,attachments=attachments)
                return ('Reconstructing and independently verifying the existing execution plan. '
                        'Legacy later phases reopen at Phase 2 only after verification; existing files and evidence are retained.')
            if not adaptive and phase in {'working_phase_3', 'working_phase_4'} and coordinator.advance_public_phase(meta['id']):
                return 'All public phase targets verified. The project phase has advanced.'
            if adaptive and coordinator.advance_adaptive_phase(meta['id']):
                return 'All approved adaptive milestones verified; project phase advanced.'
            snapshot = coordinator.snapshot(project_niche_folder(path))
            row = next((row for row in snapshot['projects'] if row['project_id'] == meta['id']), None)
            canonical_build = not adaptive and phase == 'working_phase_2' and path.name == 'project.md'
            public_targets = not adaptive and phase in {'working_phase_3', 'working_phase_4'} and income_model(meta) == PRODUCT
            if public_targets and not meta.get('execution_targets'):
                raise ValueError('The approved research has no explicit release/marketing targets. Verify the target plan before publishing.')
            if not row or (not row['eligible'] and not canonical_build and not public_targets and not adaptive):
                raise ValueError('No eligible milestone. Review the saved checkpoint, blockers or pending approvals.')
            if canonical_build:
                from .project_update import validate_verified_research
                _, body = parse_project(path.read_text(encoding='utf-8'), str(path))
                validate_verified_research(meta, meta, body)
            options = dict(phase=phase, instructions=instructions, model_choice=model_choice,
                           effort=effort, attachments=attachments, canonical_build=canonical_build, public_targets=public_targets,
                           adaptive_plan=adaptive)
            worker = coordinator.register(project_niche_folder(path), kind='background',
                                          project_id=meta['id'], label=meta['title'][:120], work_options=options)
            try:
                self.host.supervisor.start(worker['id'])
            except Exception:
                coordinator.set_worker_state(worker['id'], 'stopped')
                raise
        return 'Scoped execution queued.'

    def execution_folder(self, selection):
        from .adaptive_execution import artifact_root
        path, meta = self._project(selection)
        if meta.get('phase_plan'):
            return artifact_root(self.host.coordinator, meta['id'])
        if phase_of(meta) in {'working_phase_3','working_phase_4'}:
            # Show retained publication drafts, not merely the source folder.
            # The directory is private and belongs only to the selected project.
            from .runner import _ensure_private_dir
            private = self.host.coordinator.db_path.parent
            return _ensure_private_dir(private / 'worker-runs' / meta['id'], private)
        return path.parent / 'work' if path.name == 'project.md' else path.parent

    def research_activity(self, selection):
        import json
        row = self.host.research.latest(selection)
        return row if row and not json.loads(row['request']).get('discovery') else None

    def history(self, selection):
        _, meta = self._project(selection)
        return self.host.coordinator.project_work_history(meta['id'])

    def stop(self, selection):
        _, meta = self._project(selection)
        self.host.schedules.dequeue(meta['id'])
        for row in self.host.coordinator.project_work_history(meta['id']):
            if row['state'] == 'running':
                self.host.supervisor.stop(row['worker_id'])
        prior = self.host.research.latest(selection)
        if prior and prior['status'] in {'queued', 'running'}:
            import json
            if not json.loads(prior['request']).get('discovery'):
                self.host.research.stop(selection)
