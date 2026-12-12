"""Explicit, independently approved work requirements for different income models."""
import json
import re
from pathlib import Path
from business_portfolio.tools.income_models import PRODUCT, CONTENT, INVESTMENT
from .delivery_verification import validate_delivery_target
from .task_files import output_path
from .development import _test_kind, EXECUTABLE_OUTPUT_SUFFIXES, TEST_DESCRIPTION

PHASES = ('working_phase_2', 'working_phase_3', 'working_phase_4')


def clean(value, limit):
    from .runner import SENSITIVE_TEXT
    if not isinstance(value, str) or not value.strip() or len(value) > limit or SENSITIVE_TEXT.search(value):
        raise ValueError('An approved milestone needs bounded non-sensitive text.')
    return value.strip()


def milestone_id(phase, index):
    return 'adaptive-' + phase[-1] + '-' + f'{index+1:02}'


def validate_plan(value, model):
    if not isinstance(value, dict) or set(value) != {'scope', 'reason', 'phases'}:
        raise ValueError('Execution plan needs scope, reason and three explicit phase lists.')
    scope = value['scope']
    if scope not in {'local', 'external'} or (model in {PRODUCT, CONTENT} and scope != 'external'):
        raise ValueError('Product/content completion must include actual external delivery.')
    reason = clean(value['reason'], 2000)
    phases = value['phases']
    if not isinstance(phases, dict) or set(phases) != set(PHASES):
        raise ValueError('Provide Phase 2, Phase 3 and Phase 4 execution milestones.')
    available = set()
    result = {}
    for phase in PHASES:
        items = phases[phase]
        if not isinstance(items, list) or not 1 <= len(items) <= 20:
            raise ValueError('Each phase needs 1–20 measurable milestones.')
        checked = []
        titles = set()
        for item in items:
            required = {'kind', 'title', 'criteria', 'inputs'}
            if not isinstance(item, dict) or not required <= set(item):
                raise ValueError('Invalid milestone fields.')
            title = clean(item['title'], 180)
            if title.casefold() in titles:
                raise ValueError('Duplicate milestone title.')
            titles.add(title.casefold())
            criteria = item['criteria']
            if not isinstance(criteria, list) or not 1 <= len(criteria) <= 20:
                raise ValueError('Each milestone needs acceptance criteria.')
            criteria = [clean(x, 1000) for x in criteria]
            inputs = item['inputs']
            if (not isinstance(inputs, list) or len(inputs) > 40
                    or any(not isinstance(x, str) for x in inputs)
                    or len(set(inputs)) != len(inputs) or not set(inputs) <= available):
                raise ValueError('Inputs must reference exact outputs of earlier milestones.')
            spec = dict(kind=item['kind'], title=title, criteria=criteria, inputs=inputs)
            if item['kind'] == 'local':
                if set(item) - required - {'outputs', 'tests'}:
                    raise ValueError('Unexpected local milestone fields.')
                outputs = item.get('outputs')
                if not isinstance(outputs, list) or not 1 <= len(outputs) <= 20:
                    raise ValueError('A local milestone needs actual output files.')
                # Check syntax without touching the project. Existing-path safety
                # is also enforced when the real workspace is opened.
                for name in outputs:
                    output_path(Path.cwd() / '.unmaterialized-adaptive-plan', name)
                folded = {p.casefold() for p in outputs}
                if len(folded) != len(outputs) or folded.intersection(p.casefold() for p in available):
                    raise ValueError('Each output has one owning milestone; use inputs for previous files.')
                tests = item.get('tests', [])
                if (not isinstance(tests, list) or any(not isinstance(x, str) for x in tests)
                        or len(set(tests)) != len(tests) or not set(tests) <= set(outputs + inputs)
                        or any(not _test_kind(x) for x in tests)):
                    raise ValueError('Declare exact ' + TEST_DESCRIPTION + '.')
                if any(Path(x).suffix.lower() in EXECUTABLE_OUTPUT_SUFFIXES for x in outputs) and not tests:
                    raise ValueError('Executable code deliverables require executable tests.')
                spec.update(outputs=outputs, tests=tests)
                available.update(outputs)
            elif item['kind'] == 'delivery':
                if set(item) != required | {'target'} or scope != 'external' or phase == PHASES[0]:
                    raise ValueError('Delivery milestones belong only to approved external execution or optimization.')
                spec['target'] = validate_delivery_target(item['target'])
                if model == INVESTMENT and spec['target']['mode'] != 'account':
                    raise ValueError('Financial transactions require actual owner-authorized account evidence, not a public page.')
            else:
                raise ValueError('Choose a local deliverable or independently verified external delivery.')
            checked.append(spec)
        result[phase] = checked
    if scope == 'external' and not any(x['kind'] == 'delivery' for x in result[PHASES[1]]):
        raise ValueError('An external execution plan requires actual Phase 3 delivery evidence.')
    if model in {PRODUCT, CONTENT} and not any(x['kind']=='delivery' and x['target']['mode']=='public'
                                                for x in result[PHASES[1]]):
        raise ValueError('Public content/products need a verified public release.')
    if model == PRODUCT and not any(x['kind']=='delivery' and x['target']['mode']=='public'
                                    for x in result[PHASES[2]]):
        raise ValueError('Products require actual approved marketing placements.')
    return dict(scope=scope, reason=reason, phases=result)


def verify_coverage(plan, targets):
    if not targets:
        return
    for phase, key in ((PHASES[1], 'release'), (PHASES[2], 'marketing')):
        actual = {x['target']['platform'].casefold(): x['target']['host']
                  for x in plan['phases'][phase] if x['kind']=='delivery' and x['target']['mode']=='public'}
        for target in targets[key]:
            if actual.get(target['platform'].casefold()) != target['host']:
                raise ValueError('The execution plan omits an approved public destination: ' + target['platform'])


def plans_for(meta, phase, record_sha256):
    from business_portfolio.tools.income_models import income_model
    from .public_execution import validate_targets
    plan = validate_plan(meta.get('phase_plan'), income_model(meta))
    if meta.get('execution_targets'):
        verify_coverage(plan, validate_targets(meta['execution_targets']))
    items = plan['phases'][phase]
    return [dict(id=milestone_id(phase, index), title=spec['title'],
                 criteria='\n'.join(spec['criteria'])[:12000], weight=1,
                 depends_on=[milestone_id(phase, index-1)] if index else [],
                 verification=dict(kind='adaptive', phase=phase, record_sha256=record_sha256, spec=spec))
            for index, spec in enumerate(items)]


def install_migrated_plan(repo, selection, report, *, expected_sha256, run_id):
    """Install a separately reviewed plan on an already researched active record.

    Later legacy phases are reopened at Phase 2 rather than inventing missing
    receipts. Historic evidence and files are retained; permissions never expand.
    The caller holds a verified source-backed research result.
    """
    import hashlib
    from .project_lifecycle import record_path, project_phase, _single_writer, _atomic_text
    from business_portfolio.tools.project_workflow import VERSION, upgrade_record
    from datetime import datetime, timezone
    from .project_update import validate_verified_research
    from business_portfolio.tools.build_browser import parse_project
    from business_portfolio.tools.income_models import income_model
    path = record_path(repo, selection)
    with _single_writer(Path(repo) / 'business_portfolio'):
        raw = path.read_bytes()
        meta, body = parse_project(raw.decode('utf-8'), str(path))
        if meta.get('phase_plan_research_run') == run_id and meta.get('phase_plan'):
            return
        old_phase = project_phase(meta)
        if hashlib.sha256(raw).hexdigest() != expected_sha256 or old_phase not in PHASES:
            raise ValueError('The project changed; verify its current plan instead.')
        if meta.get('phase_plan'):
            raise ValueError('An approved execution plan already exists.')
        validate_verified_research(meta, meta, body)
        data = json.loads(report)
        if not isinstance(data, dict) or set(data) != {'verdict','report','phase_plan'} or data['verdict'] != 'GO':
            raise ValueError('Independent plan migration did not pass.')
        plan = validate_plan(data['phase_plan'], income_model(meta))
        if meta.get('execution_targets'):
            verify_coverage(plan, meta['execution_targets'])
        findings = clean(data['report'], 30000)
        meta, body = upgrade_record(meta, body)
        if old_phase != PHASES[0]:
            # Earlier progress may have been valid in its own workflow, but
            # cannot satisfy the new plan's exact acceptance criteria.
            history = meta.setdefault('phase_history', [])
            if not isinstance(history, list):
                raise ValueError('Invalid phase history; reconcile before migrating.')
            previous = dict(run_id=run_id, previous_phase=old_phase,
                            previous_record_sha256=expected_sha256)
            for key in ('verified_public_results', 'verified_adaptive_results'):
                if key in meta:
                    previous[key] = meta.pop(key)
            archive = meta.setdefault('execution_reconciliation_history', [])
            if not isinstance(archive, list):
                raise ValueError('Invalid execution reconciliation history.')
            archive.append(previous)
            history.append(dict(actor='codex', workflow_version=VERSION, 
                                **{'from': old_phase, 'to': PHASES[0]},
                                at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                evidence='Independently reviewed legacy execution plan installed; prior evidence preserved, Phase 2 reopened for actual verification.'))
            meta['project_phase'] = PHASES[0]
        meta['phase_plan'] = plan
        meta['phase_plan_research_run'] = run_id
        updated = '---\n' + json.dumps(meta,ensure_ascii=False,indent=2) + '\n---\n\n' + body.rstrip() + (
            '\n\n## Verified execution plan migration\n\n' + findings + '\n')
        if path.read_bytes() != raw:
            raise ValueError('The project changed before plan migration.')
        _atomic_text(path, updated)


def published_manifest(meta, phase=None):
    """Canonical hashes, not confidential deliverable contents or account URLs."""
    result = {}
    for key in PHASES:
        if key == phase:
            break
        for item in meta.get('verified_adaptive_results', {}).get(key, []):
            result.update(item.get('manifest', {}))
    return result
