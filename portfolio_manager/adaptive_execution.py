"""Project-owned local deliverables and independently observed execution outcomes.

Local artifacts remain in private controller storage keyed by the stable project
ID. Public canonical records retain only safe hash-bound receipts. Model access
is restricted to the exact approved milestone inputs/outputs.
"""
import hashlib
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from portfolio_autopilot.codex_relay.config import Config, safe_path
from portfolio_autopilot.codex_relay.workspace import Workspace
from .adaptive_plan import published_manifest
from .delivery_verification import check_receipt
from .task_files import TaskFiles, output_path, inspect_file, TOTAL_LIMIT, NAME as FILE_NAME, TOOL as FILE_TOOL


def artifact_root(coordinator, ident):
    from .runner import _ensure_private_dir
    if not isinstance(ident, str) or not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', ident):
        raise ValueError('Invalid stable project ID.')
    private = coordinator.db_path.parent
    if private.resolve().is_relative_to(coordinator.repo):
        raise ValueError('Adaptive execution requires private state outside the repository.')
    return _ensure_private_dir(private / 'project-execution' / ident, private)


def manifest(root, paths):
    result, total = {}, 0
    for name in paths:
        path = output_path(root, name)
        result[name] = inspect_file(path)
        total += path.stat().st_size
        if total > TOTAL_LIMIT:
            raise ValueError('Project milestone artifacts exceed the combined file limit.')
    return result


def read_receipt(coordinator, path, ident, task):
    """Revalidate exact artifacts and a host-authored private evidence receipt."""
    rule = task['verification']
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    spec = rule['spec']
    for key, expected in (('project_id', ident), ('task_id', task['id']), ('phase', rule['phase']),
                          ('record_sha256', rule['record_sha256']), ('spec', spec)):
        if data.get(key) != expected:
            raise ValueError('Adaptive evidence does not match the approved milestone.')
    root = artifact_root(coordinator, ident)
    if data.get('inputs') != manifest(root, spec['inputs']):
        raise ValueError('A verified milestone input has changed.')
    if spec['kind'] == 'local':
        if data.get('outputs') != manifest(root, spec['outputs']):
            raise ValueError('A verified local deliverable has changed.')
        tests = data.get('tests_run')
        if type(tests) is not int or tests < (1 if spec['tests'] else 0):
            raise ValueError('The approved executable tests did not pass.')
        if not isinstance(data.get('review'), str) or not data['review'].strip():
            raise ValueError('Independent local acceptance is missing.')
    else:
        if data.get('outputs') != {}:
            raise ValueError('Delivery evidence must not invent local outputs.')
        check_receipt(data.get('delivery'), identity(ident, task['id'], rule['record_sha256']),
                      spec['target'], data['inputs'])
    return data


def identity(project_id, task_id, record_sha256):
    return 'project:' + project_id + ':' + task_id + ':' + record_sha256


class AdaptiveExecutor:
    def __init__(self, coordinator, delivery_verifier, *, executor=None, verifier=None):
        from .runner import OfficialExecutor
        self.coordinator = coordinator
        self.delivery_verifier = delivery_verifier
        self.executor = executor or OfficialExecutor()
        self.verifier = verifier

    def run(self, claim, stop, emit, save_session):
        from .runner import _ensure_private_dir, _text, SENSITIVE_TEXT
        from business_portfolio.tools.build_browser import parse_project
        from .delivery_context import delivery_profile
        project_id, task = claim['project_id'], claim['task']
        rule, work = task['verification'], claim['work_options']
        spec = rule['spec']
        if stop.is_set() or rule['record_sha256'] != claim['record_sha256'] or work.get('phase') != rule['phase']:
            raise ValueError('The adaptive milestone is stale or outside the current phase.')
        source = safe_path(self.coordinator.repo, claim['record_path'])
        record = source.read_bytes()
        if hashlib.sha256(record).hexdigest() != claim['record_sha256']:
            raise ValueError('The project record changed.')
        meta, _ = parse_project(_text(record), str(source))
        private = self.coordinator.db_path.parent
        root = artifact_root(self.coordinator, project_id)
        run = _ensure_private_dir(private / 'worker-runs' / project_id / uuid4().hex, private)
        inputs = manifest(root, spec['inputs'])
        if inputs != claim.get('adaptive_inputs', {}):
            raise ValueError('Required prior artifacts are not verified or have changed.')
        for name, sha in published_manifest(meta, rule['phase']).items():
            if inspect_file(output_path(root, name)) != sha:
                raise ValueError('A prior verified phase artifact has changed: ' + name)
        evidence = dict(project_id=project_id, task_id=task['id'], phase=rule['phase'],
                        record_sha256=rule['record_sha256'], spec=spec, inputs=inputs, outputs={})
        if spec['kind'] == 'delivery':
            records, _ = self.coordinator._catalog()
            owner = delivery_profile(self.coordinator, project_id, records=records)
            if not self.delivery_verifier:
                raise ValueError('An independent delivery verifier is unavailable.')
            evidence['delivery'] = self.delivery_verifier.verify(
                account=owner, identity=identity(project_id, task['id'], rule['record_sha256']),
                target=spec['target'], title=meta['title'] + ' — ' + spec['title'],
                manifest=inputs, criteria=spec['criteria'], instructions=work.get('instructions', ''),
                model=work.get('model_choice', ''), effort=work.get('effort', ''), stop=stop)
            emit('PROJECT_WORK_ACCEPTANCE', evidence['delivery']['report'])
        else:
            evidence.update(self._local(claim, root, run, record, inputs, stop, emit, save_session))
        if stop.is_set() or manifest(root, spec['inputs']) != inputs:
            raise InterruptedError('The milestone stopped or its prior inputs changed.')
        if spec['kind'] == 'local' and manifest(root, spec['outputs']) != evidence['outputs']:
            raise ValueError('Local deliverables changed after independent review.')
        raw = json.dumps(evidence, ensure_ascii=False, sort_keys=True).encode('utf-8')
        if SENSITIVE_TEXT.search(raw.decode('utf-8')):
            raise ValueError('Protected evidence cannot be retained in an adaptive receipt.')
        receipt = run / 'verified-adaptive-milestone.json'
        with receipt.open('xb') as f:
            f.write(raw)
        return dict(kind='verified_adaptive_milestone', path=str(receipt),
                    sha256=hashlib.sha256(raw).hexdigest())

    def _local(self, claim, root, run, record, inputs, stop, emit, save_session):
        from .runner import _text, _ensure_private_dir
        from .chat_attachments import attachment_context, image_inputs
        from .development import BubblewrapVerifier, CandidateTestFailure
        from .delivery_verification import digest
        spec, work = claim['task']['verification']['spec'], claim['work_options']
        outputs = spec['outputs']
        allowed = tuple(dict.fromkeys([*spec['inputs'], *outputs]))
        staged_root = _ensure_private_dir(run / 'workspace', run)
        (staged_root / 'PROJECT.md').write_bytes(record)
        (staged_root / 'AGENTS.md').write_text(
            'Only approved project deliverables are accessible through relay tools. No external actions.\n', encoding='utf-8')
        staged = SimpleNamespace(root=staged_root, run_dir=run, repo=self.coordinator.repo)
        workspace = Workspace(root, allowed, lambda: not stop.is_set(), lambda *_: None, run / 'backups')
        attachments = work.get('attachments', [])
        feedback = ''
        for attempt in range(3):
            read_hashes = {}
            files = TaskFiles(root, allowed, run / ('staging-' + str(attempt)), lambda: not stop.is_set())
            def relay(args):
                op, name = args.get('operation'), args.get('path')
                if op == 'read' and name in {'PROJECT.md', 'AGENTS.md'}:
                    raw = (staged_root / name).read_bytes()
                    return dict(exists=True, content=_text(raw), sha256=hashlib.sha256(raw).hexdigest())
                if op == 'write':
                    if name not in outputs:
                        raise ValueError('Inputs are read-only.')
                    _text(args['content'].encode('utf-8'))
                return workspace.call(args)
            def binary(_name, args):
                if args.get('operation') == 'write' and args.get('path') not in outputs:
                    raise ValueError('Inputs are read-only.')
                return files.call(args)
            restricted = SimpleNamespace(paths=('PROJECT.md',), call=relay,
                                         extra_tools={FILE_NAME: FILE_TOOL}, call_extra=binary,
                                         image_inputs=image_inputs(attachments))
            restricted.tracker_grant = lambda: (root, allowed, outputs, relay)
            prompt = json.dumps(dict(task='Complete the actual approved local milestone. Read PROJECT.md. '
                'Create all exact outputs and inspect any declared prior inputs. Do not create only a status report '
                'when the approved milestone requires a functional deliverable. Keep inputs unchanged. '
                'Use relay_workspace for text, portfolio_task_file for binary or larger files. '
                'No external action or arbitrary shell is authorized. Host will execute declared tests. '
                'Return kind=result only when actual outputs are ready for independent review.',
                spec=spec, prior_inputs=inputs, owner_instructions=work.get('instructions',''),
                attachments=attachment_context(attachments), prior_work=work.get('prior_work',[]),
                repair_feedback=feedback), ensure_ascii=False)
            try:
                with self.executor.session(staged, stop) as config:
                    if work.get('model_choice'):
                        config.model = work['model_choice']
                    if work.get('effort'):
                        config.reasoning_effort = work['effort']
                    result = self.executor._turn(config, prompt, restricted, stop, emit, save_session)
            finally:
                files.close()
            if stop.is_set():
                raise InterruptedError('Stopped before local acceptance.')
            emit('PROJECT_WORK_REPLY', result.get('summary',''))
            if result['kind'] != 'result':
                raise ValueError('Local milestone needs attention: ' + str(result.get('summary',''))[:500])
            result_manifest = manifest(root, outputs)
            if manifest(root, spec['inputs']) != inputs:
                raise ValueError('Prior verified input changed during work.')
            count = 0
            if spec['tests']:
                test_root = _ensure_private_dir(run / ('test-' + str(attempt)), run)
                for name in allowed:
                    source = output_path(root, name)
                    target = output_path(test_root, name)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
                # Only exact approved files are mounted read-only, with no network
                # and no owner environment. Existing inputs remain read-only.
                test_workspace = SimpleNamespace(root=test_root, scope=SimpleNamespace(
                    folder='deliverables', test_paths=tuple(spec['tests'])))
                verifier = self.verifier or BubblewrapVerifier(
                    Config().wsl_distribution if __import__('os').name == 'nt' else None,
                    capture_failure=True)
                try:
                    count = verifier.run(test_workspace, stop)
                except CandidateTestFailure as error:
                    if attempt == 2:
                        raise
                    feedback = error.output[:6000]
                    continue
                if type(count) is not int or count < 1:
                    raise ValueError('No executable test passed.')
            break
        expected = {**inputs, **result_manifest}
        observed = {}
        files = TaskFiles(root, allowed, run / 'review-files', lambda: not stop.is_set(), readonly=True)
        def readonly(args):
            if args.get('operation') not in {'read','list','check'}:
                raise ValueError('Independent acceptance is read-only.')
            name = args.get('path')
            if args.get('operation') == 'read' and name in {'PROJECT.md','AGENTS.md'}:
                raw = (staged_root / name).read_bytes()
                value = dict(exists=True, content=_text(raw), sha256=hashlib.sha256(raw).hexdigest())
            else:
                value = workspace.call(args)
            if args.get('operation') == 'read' and value.get('exists'):
                observed[name] = value['sha256']
            return value
        reviewer = SimpleNamespace(paths=('PROJECT.md',), call=readonly,
                                   extra_tools={FILE_NAME: FILE_TOOL}, call_extra=lambda _n,a: files.call(a))
        # Indexed reads must never count as the independent verifier's full-file review.
        reviewer.tracker_grant = lambda: (root, allowed, (), workspace.call)
        prompt = json.dumps(dict(task='Independently assess the exact actual deliverables against PROJECT.md and all '
            'approved milestone acceptance criteria. Read the record and every input/output in full. '
            'Do not modify anything. Confirm tests only as recorded by the host; candidate-authored tests alone '
            'do not establish acceptance. Return kind=result with summary JSON {"verdict":"GO","checked":criteria,'
            '"report":"factual acceptance findings"} only if the actual work is complete.',
            spec=spec, manifest=expected, host_tests_run=count), ensure_ascii=False)
        try:
            with self.executor.session(staged, stop) as config:
                if work.get('model_choice'):
                    config.model = work['model_choice']
                if work.get('effort'):
                    config.reasoning_effort = work['effort']
                result = self.executor._turn(config, prompt, reviewer, stop, emit, lambda _: None)
            observed.update(files.reviewed)
        finally:
            files.close()
        if (observed.get('PROJECT.md') != hashlib.sha256(record).hexdigest()
                or any(observed.get(name) != sha for name, sha in expected.items())):
            raise ValueError('Independent acceptance did not read every exact approved input and output.')
        try:
            review = json.loads(result['summary'])
            report = review['report']
            if (result['kind'] != 'result' or review['verdict'] != 'GO' or review['checked'] != spec['criteria']
                    or not isinstance(report,str) or not report.strip() or len(report) > 12000):
                raise ValueError('Acceptance not confirmed.')
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError('Independent milestone acceptance failed.') from exc
        emit('PROJECT_WORK_ACCEPTANCE', report.strip())
        return dict(outputs=result_manifest, tests_run=count, review=report.strip())
