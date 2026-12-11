"""Owner-only, exact verified deliverables for the scoped upload review UI."""
import json
from functools import partial

from business_portfolio.tools.project_ownership import account_owner
from business_portfolio.tools.project_workflow import phase_of
from .adaptive_execution import artifact_root, manifest, read_receipt
from .adaptive_plan import plans_for, published_manifest
from .delivery_verification import validate_delivery_target, account_url
from .task_files import output_path


def _scope(host, account, title, target, root, expected):
    control = host.coordinator.control()
    if control['stopped'] or control['emergency']:
        raise ValueError('Resume Portfolio Manager before preparing delivery.')
    if not account:
        raise ValueError('An owning franchise account is required for this browser.')
    target = validate_delivery_target(target)
    if not expected or manifest(root, expected) != expected:
        raise ValueError('No unchanged verified deliverables are available for upload.')
    return dict(account=account, title=title, target=target, files=[
        dict(name=name, path=str(output_path(root, name)), sha256=sha)
        for name, sha in expected.items()])


def task_delivery_context(host, account, ident):
    task = host.franchise_tasks.get(account, ident)
    plan = json.loads(task['plan'])
    if task['phase'] != 'release' or task['status'] in {'running', 'absorbed'}:
        raise ValueError('Select a verified, idle task awaiting delivery.')
    if plan['delivery'] != 'external' or not plan.get('delivery_target'):
        raise ValueError('Configure the external delivery target first.')
    return _scope(host, account, task['title'], plan['delivery_target'],
                  host.franchise_tasks.folder(account, ident), json.loads(task['manifest'] or '{}'))


def project_delivery_context(host, selection):
    coordinator = host.coordinator
    path, meta = host.project_work._project(selection)
    phase = phase_of(meta)
    if phase not in {'working_phase_3', 'working_phase_4'} or not meta.get('phase_plan'):
        raise ValueError('Select an adaptive project awaiting external delivery.')
    records, _ = coordinator._catalog()
    account = account_owner(records[meta['id']], records)
    row = next((p for p in coordinator.snapshot()['projects'] if p['project_id'] == meta['id']), None)
    if not row or row['status'] == 'working' or row.get('uncertain_effects'):
        raise ValueError('Stop active work and reconcile uncertain effects before delivery.')
    expected = published_manifest(meta, phase)
    tasks = row['milestones']
    # Same-phase verified outputs can also be inputs of the next delivery.
    for task in tasks:
        if not task.get('verified'):
            break
        if (task.get('verification') or {}).get('kind') == 'adaptive':
            expected.update(read_receipt(coordinator, task['evidence']['path'], meta['id'], task)['outputs'])
    plans = plans_for(meta, phase, records[meta['id']]['content_sha256'])
    verified_ids = {task['id'] for task in tasks if task.get('verified')}
    pending = next((p for p in plans if p['id'] not in verified_ids), None)
    if not pending or pending['verification']['spec']['kind'] != 'delivery':
        raise ValueError('Complete the preceding verified work before opening delivery.')
    spec = pending['verification']['spec']
    if not set(spec['inputs']) <= set(expected):
        raise ValueError('Required delivery inputs have not been verified.')
    return _scope(host, account, meta['title'] + ' — ' + spec['title'], spec['target'],
                  artifact_root(coordinator, meta['id']), {name: expected[name] for name in spec['inputs']})


def verify_upload_scope(provider, account, chosen, review):
    """Re-read the authoritative scope before approving and immediately before sending."""
    current = provider()
    if current['account'] != account or chosen not in current['files']:
        raise ValueError('The verified delivery scope or file changed. Prepare it again.')
    if review['sha256'] != chosen['sha256']:
        raise ValueError('The staged bytes differ from the independently verified deliverable.')
    account_url(review['destination'], current['target'])
