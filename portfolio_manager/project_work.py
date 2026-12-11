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
            snapshot = coordinator.snapshot(project_niche_folder(path))
            row = next((row for row in snapshot['projects'] if row['project_id'] == meta['id']), None)
            canonical_build = phase == 'working_phase_2' and path.name == 'project.md'
            if not row or (not row['eligible'] and not canonical_build):
                raise ValueError('No eligible milestone. Review the saved checkpoint, blockers or pending approvals.')
            if canonical_build:
                from .project_update import validate_verified_research
                _, body = parse_project(path.read_text(encoding='utf-8'), str(path))
                validate_verified_research(meta, meta, body)
            options = dict(phase=phase, instructions=instructions, model_choice=model_choice,
                           effort=effort, attachments=attachments, canonical_build=canonical_build)
            worker = coordinator.register(project_niche_folder(path), kind='background',
                                          project_id=meta['id'], label=meta['title'][:120], work_options=options)
            try:
                self.host.supervisor.start(worker['id'])
            except Exception:
                coordinator.set_worker_state(worker['id'], 'stopped')
                raise
        return 'Scoped execution queued.'

    def research_activity(self, selection):
        import json
        row = self.host.research.latest(selection)
        return row if row and not json.loads(row['request']).get('discovery') else None

    def history(self, selection):
        _, meta = self._project(selection)
        return self.host.coordinator.project_work_history(meta['id'])

    def stop(self, selection):
        _, meta = self._project(selection)
        for row in self.host.coordinator.project_work_history(meta['id']):
            if row['state'] == 'running':
                self.host.supervisor.stop(row['worker_id'])
        prior = self.host.research.latest(selection)
        if prior and prior['status'] in {'queued', 'running'}:
            import json
            if not json.loads(prior['request']).get('discovery'):
                self.host.research.stop(selection)
