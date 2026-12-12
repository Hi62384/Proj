"""Owner-only, exact verified deliverables for the scoped upload review UI."""
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from business_portfolio.tools.project_ownership import account_owner
from business_portfolio.tools.project_workflow import phase_of
from .adaptive_execution import artifact_root, manifest, read_receipt
from .adaptive_plan import plans_for, published_manifest
from .delivery_verification import validate_delivery_target, account_url
from .task_files import output_path


def delivery_profile(coordinator, project_id, *, records=None):
    """Resolve one existing franchise or a private standalone project profile.

    A project profile is not a franchise record and grants no external action.
    Only active, public release/marketing projects may use it.
    """
    if records is None:
        records, _ = coordinator._catalog()
    record = records.get(project_id)
    if not record:
        return None
    owner = account_owner(record, records)
    if owner:
        return owner
    if (record.get('privacy') != 'public' or phase_of(record) not in
            {'working_phase_3', 'working_phase_4'} or
            not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id)):
        return None
    return 'project-' + project_id


def _scope(host, account, title, target, root, expected, *, binding=None):
    control = host.coordinator.control()
    if control['stopped'] or control['emergency']:
        raise ValueError('Resume Portfolio Manager before preparing delivery.')
    if not account:
        raise ValueError('An active project or owning franchise browser is required.')
    target = validate_delivery_target(target)
    if manifest(root, expected) != expected:
        raise ValueError('The independently verified deliverables have changed.')
    return dict(account=account, title=title, target=target, binding=binding, files=[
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
                  host.franchise_tasks.folder(account, ident), json.loads(task['manifest'] or '{}'),
                  binding={'task': ident, 'phase': task['phase'], 'plan': task['plan']})


def project_delivery_context(host, selection):
    coordinator = host.coordinator
    path, meta = host.project_work._project(selection)
    phase = phase_of(meta)
    if phase not in {'working_phase_3', 'working_phase_4'}:
        raise ValueError('Select a project awaiting release or marketing.')
    records, _ = coordinator._catalog()
    account = delivery_profile(coordinator, meta['id'], records=records)
    row = next((p for p in coordinator.snapshot()['projects'] if p['project_id'] == meta['id']), None)
    if not row or row['status'] == 'working' or row.get('uncertain_effects'):
        raise ValueError('Stop active work and reconcile uncertain effects before delivery.')
    if not meta.get('phase_plan'):
        return _public_delivery_scope(host, path, meta, phase, account, row, records[meta['id']])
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
                  artifact_root(coordinator, meta['id']), {name: expected[name] for name in spec['inputs']},
                  binding={'project': meta['id'], 'milestone': pending['id'],
                           'record_sha256': records[meta['id']]['content_sha256']})


def _verified_source_archive(coordinator, project_id, candidate, files):
    """Create a deterministic source bundle of precisely the reviewed bytes.

    This is a source package, not proof of a compiled distribution or external
    publication. No unreviewed files, secrets, or private project metadata enter it.
    """
    from .runner import _ensure_private_dir
    from .coordinator import _safe_path
    from .browser_uploads import MAX_UPLOAD_BYTES
    if (not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id)
            or not re.fullmatch(r'[a-f0-9]{64}', candidate)):
        raise ValueError('Invalid verified source package identity.')
    if len(files) < 2 or len(files) > 120:
        return None
    total = 0
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file, name, sha in sorted(files, key=lambda row: row[1]):
            # Review receipts can include legitimately empty files. Include
            # those in the archive even though they are not individually useful.
            relative = PurePosixPath(name)
            if (relative.is_absolute() or relative.as_posix() != name or
                    any(p.startswith('.') for p in relative.parts) or '\\' in name):
                raise ValueError('The verified archive contains an unsafe path.')
            total += file.stat().st_size
            if total > 8_000_000:
                return None
            with file.open('rb') as stream:
                data = stream.read(8_000_001)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError('The independently verified build has changed.')
            entry = zipfile.ZipInfo(name, (1980,1,1,0,0,0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    data = buffer.getvalue()
    if len(data) > MAX_UPLOAD_BYTES:
        return None
    private = coordinator.db_path.parent
    directory = _ensure_private_dir(private / 'delivery-packages' / project_id / candidate, private)
    filename = project_id + '-verified-source.zip'
    target = directory / filename
    expected = hashlib.sha256(data).hexdigest()
    if target.exists() or target.is_symlink():
        existing = _safe_path(directory, target)
        if not existing.is_file() or existing.stat().st_size != len(data):
            raise ValueError('The verified source package changed.')
        with existing.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise ValueError('The verified source package changed.')
    else:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        try:
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return dict(name=filename, path=str(target), sha256=expected)


def _public_delivery_scope(host, path, meta, phase, account, row, record):
    """Use the approved public target and the exact independently tested build.

    Existing manually released projects can use reviewed text forms, but do
    not gain uploadable files by merely declaring old work complete.
    """
    from .public_execution import PHASE_KEYS, validate_targets
    from .integrated_build import validate_review_receipt
    from .coordinator import _safe_path
    from .task_files import BLOCKED
    from .browser_uploads import MAX_UPLOAD_BYTES
    coordinator = host.coordinator
    targets = validate_targets(meta.get('execution_targets'))[PHASE_KEYS[phase]]
    prefix = PHASE_KEYS[phase]
    completed = {t['id'] for t in row['milestones'] if t.get('verified')
                 and (t.get('verification') or {}).get('phase') == phase}
    pending = next(((f'{prefix}-{i:02d}', t) for i, t in enumerate(targets, 1)
                    if f'{prefix}-{i:02d}' not in completed), None)
    if not pending:
        raise ValueError('All approved destinations are verified. Resume Work to advance.')
    ident, target = pending
    if any((t.get('verification') or {}).get('kind') == 'public_target'
           and (t.get('verification') or {}).get('phase') == phase
           and (t.get('verification') or {}).get('record_sha256') != record['content_sha256']
           for t in row['milestones']):
        raise ValueError('Reconcile the changed approved targets before delivery.')
    expected = []
    bundle_files = []
    bundle_allowed = True
    # The archived Phase 2 task is host evidence, not a user-supplied path.
    with coordinator._database() as db:
        archived = db.execute("SELECT detail FROM history WHERE project_id=? AND kind='verified_phase_2' ORDER BY rowid DESC LIMIT 1",
                              (meta['id'],)).fetchone()
    if archived:
        task = json.loads(archived['detail'])
        evidence = task['evidence']
        root = coordinator.db_path.parent / 'worker-runs' / meta['id']
        checkpoint = _safe_path(root, Path(evidence['path']))
        review = validate_review_receipt(checkpoint, evidence['sha256'], meta['id'], evidence['independent_review'])
        marker = 'Integrated Phase 2: independently reviewed, executable tests passed, candidate SHA-256 ' + evidence['sha256']
        if not any(x.get('from') == 'working_phase_2' and x.get('to') == 'working_phase_3'
                   and x.get('evidence') == marker for x in meta.get('phase_history', []) if isinstance(x, dict)):
            raise ValueError('The build checkpoint is no longer linked to the approved project.')
        work = path.parent / 'work'
        for name, sha in review['files'].items():
            if name == 'PROJECT.md':
                continue
            file = _safe_path(work, host.repo / name)
            if not file.is_file():
                raise ValueError('The independently verified build has changed.')
            with file.open('rb') as stream:
                actual = hashlib.file_digest(stream, 'sha256').hexdigest()
            if actual != sha:
                raise ValueError('The independently verified build has changed.')
            relative = file.relative_to(work)
            # Empty source files (e.g. __init__.py) are legitimate parts of a
            # tested build, but not individually useful upload deliverables.
            if file.suffix.lower() in BLOCKED or any(part.startswith('.') for part in relative.parts):
                bundle_allowed = False
                continue
            bundle_files.append((file, relative.as_posix(), sha))
            if 0 < file.stat().st_size <= MAX_UPLOAD_BYTES:
                expected.append(dict(name=relative.as_posix(), path=str(file), sha256=sha))
        if bundle_allowed and phase == 'working_phase_3':
            package = _verified_source_archive(coordinator, meta['id'], evidence['sha256'], bundle_files)
            if package:
                expected.append(package)
    control = coordinator.control()
    if control['stopped'] or control['emergency'] or not account:
        raise ValueError('Resume Portfolio Manager and select an active delivery browser.')
    return dict(account=account, title=meta['title'] + ' — ' + target['platform'],
                target=validate_delivery_target(dict(target, mode='public')), files=expected,
                binding={'project': meta['id'], 'milestone': ident, 'record_sha256': record['content_sha256']})


def verify_form_scope(provider, account, expected, review):
    """Revalidate the exact reviewed delivery before any network submission."""
    current = provider()
    if current != expected or current['account'] != account:
        raise ValueError('The approved delivery changed. Review the form again.')
    account_url(review['destination'], current['target'])


def verify_upload_scope(provider, account, chosen, review, expected=None):
    """Re-read the authoritative scope before approving and immediately before sending."""
    current = provider()
    if (expected is not None and current != expected) or current['account'] != account or chosen not in current['files']:
        raise ValueError('The verified delivery scope or file changed. Prepare it again.')
    if review['sha256'] != chosen['sha256']:
        raise ValueError('The staged bytes differ from the independently verified deliverable.')
    account_url(review['destination'], current['target'])
