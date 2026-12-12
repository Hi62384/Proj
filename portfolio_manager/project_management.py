"""Reversible local project and niche editing for the four-phase workspace."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import unicodedata
import uuid

from business_portfolio.tools import build_browser
from business_portfolio.tools.income_models import income_model, adaptive_draft_body, PRODUCT
from .project_lifecycle import _single_writer
from .workspace import context_path


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _title(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 180 or any(ord(c) < 32 for c in value):
        raise ValueError('Use a name between 1 and 180 characters on one line.')
    return value.strip()


def _slug(value: str) -> str:
    plain = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9]+', '-', plain).strip('-')[:60].rstrip('-')


def _niche(repo: Path, selection) -> tuple[Path, dict]:
    niche = context_path(repo, selection)
    base = repo / 'business_portfolio' / 'niches'
    if not niche.is_dir() or niche == base or not niche.is_relative_to(base):
        raise ValueError('Select an active niche or subniche folder.')
    metadata = niche / 'NICHE.json'
    if not metadata.is_file() or build_browser.linked_input(metadata):
        raise ValueError('Select an active niche or subniche folder.')
    meta = build_browser.loads(metadata.read_text(encoding='utf-8'))
    if meta.get('path') != niche.relative_to(base).as_posix() or not re.fullmatch(r'N-[a-zA-Z0-9_-]+', str(meta.get('id', ''))):
        raise ValueError('The selected niche metadata is invalid.')
    return niche, meta


def _view_snapshot(portfolio: Path) -> dict[Path, bytes | None]:
    result = {}
    for name in ('PROJECT_INDEX.json', 'PROJECT_BROWSER.html'):
        path = portfolio / name
        if path.is_symlink() or (path.exists() and build_browser.linked_input(path)):
            raise ValueError('Linked generated views are not supported.')
        result[path] = path.read_bytes() if path.exists() else None
    return result


def _atomic_bytes(path: Path, content: bytes) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('wb', dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _restore_views(snapshot: dict[Path, bytes | None]) -> None:
    for path, contents in snapshot.items():
        if contents is None:
            path.unlink(missing_ok=True)
        else:
            _atomic_bytes(path, contents)


def _local_folder(portfolio: Path, *parts: str) -> Path:
    """Create private recovery storage without following a linked ancestor."""
    current = portfolio
    for part in ('.local', *parts):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', part) or part in {'.', '..'}:
            raise ValueError('Invalid recovery directory.')
        current = current / part
        if current.exists() or current.is_symlink():
            if not current.is_dir() or build_browser.linked_input(current):
                raise ValueError('Recovery storage is unsafe; remove the linked location first.')
        else:
            current.mkdir()
    return current


def _backup_record(portfolio: Path, ident: str, original: bytes) -> Path:
    directory = _local_folder(portfolio, 'project_backups', ident)
    digest = hashlib.sha256(original).hexdigest()
    path = directory / (digest + '.md')
    if path.exists() or path.is_symlink():
        if not path.is_file() or build_browser.linked_input(path) or path.read_bytes() != original:
            raise ValueError('The existing project backup is unsafe or does not match the original.')
    else:
        with path.open('xb') as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
    return path


def _record_text(metadata: dict, body: str) -> str:
    return '---\n' + json.dumps(metadata, ensure_ascii=False, indent=2) + '\n---\n\n' + body.strip() + '\n'


def _reserved_project_ids(portfolio: Path, data: dict) -> set[str]:
    """Keep identities unique across active, historical, completed and deleted work."""
    used = {row['id'] for key in ('records', 'archived_records') for row in data.get(key, [])}
    crosswalk = portfolio / 'archive/2026-11-15-taxonomy-view-v1/PROJECT_CROSSWALK.json'
    if crosswalk.is_file():
        used.update(row['id'] for row in build_browser.loads(crosswalk.read_text(encoding='utf-8')))
    private = portfolio / '.local'
    if private.exists() or private.is_symlink():
        recovery = _local_folder(portfolio, 'deleted_niches')
        for path in build_browser.walk_files(recovery):
            if build_browser.project_record_path(path):
                prior, _ = build_browser.parse_project(path.read_text(encoding='utf-8'), str(path))
                used.add(prior['id'])
    if private.exists() or private.is_symlink():
        completions = _local_folder(portfolio, 'account_completions')
        used.update(path.name for path in completions.iterdir()
                    if re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', path.name))
        deleted_projects = _local_folder(portfolio, 'deleted_projects')
        for prior_path in build_browser.walk_files(deleted_projects):
            if prior_path.name == 'project.md' and build_browser.project_record_path(prior_path):
                prior_meta, _ = build_browser.parse_project(
                    prior_path.read_text(encoding='utf-8'), str(prior_path))
                used.add(prior_meta['id'])
    completed = portfolio / 'completed_projects'
    if completed.exists() or completed.is_symlink():
        if not completed.is_dir() or build_browser.linked_input(completed):
            raise ValueError('The completed-project storage is unsafe.')
        used.update(path.stem for path in completed.glob('*.json')
                    if re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', path.stem))
    return used


def create_project(repo, selection, title: str = 'Empty project', *, parent_project=None, window_days=21,
                   account_id=None, accounts=None, discovery=None, instructions='') -> dict:
    """Create a Phase 1 placeholder directly within the selected niche."""
    repo = Path(repo).resolve(strict=True)
    portfolio = repo / 'business_portfolio'
    title = _title(title)
    if not isinstance(instructions, str) or len(instructions) > 10_000:
        raise ValueError('Use at most 10,000 characters for initial project instructions.')
    with _single_writer(portfolio):
        niche, niche_meta = _niche(repo, selection)
        data = build_browser.load_portfolio(portfolio)
        by_id = {record['id']: record for record in data['records']}
        if type(window_days) is not int or not 1 <= window_days <= 999999:
            raise ValueError('Use a valid project day limit.')
        if discovery:
            if discovery.niche_path != niche_meta['path'] or discovery.title != title:
                raise ValueError('The verified discovery no longer matches the destination.')
        today = datetime.now(timezone.utc).date()
        try:
            due = today + timedelta(days=discovery.due_days if discovery else window_days)
        except OverflowError as error:
            raise ValueError('The resulting due date is out of range.') from error
        if parent_project is not None:
            from business_portfolio.tools.project_workflow import phase_of
            from business_portfolio.tools.project_ownership import account_owner
            parent = by_id.get(parent_project)
            if not parent or parent['niche_id'] != niche_meta['id'] or phase_of(parent) == 'complete':
                raise ValueError('Select an active parent project in the same niche.')
            if (portfolio / '.local/account_completions' / parent_project / 'completion.json').exists():
                raise ValueError('Resume the parent completion before creating a subproject.')
            inherited = account_owner(parent, by_id)
            if account_id is not None and account_id != inherited:
                raise ValueError('Nested projects inherit their parent account.')
            account_id = inherited
        if account_id is not None:
            account = accounts.get(account_id) if accounts is not None else None
            if not account or account['niche_id'] != niche_meta['id']:
                raise ValueError('Select an existing account in the same niche.')
        if discovery:
            from .project_lifecycle import read_completions
            from business_portfolio.tools.project_ownership import account_owner
            prior = next((record for record in data['records'] if record.get('discovery_key') == discovery.key), None)
            if prior:
                if (prior['niche_id'] != niche_meta['id'] or prior.get('parent_project') != parent_project
                        or account_owner(prior, by_id) != account_id):
                    raise ValueError('The researched project moved to another parent. Review its current scope before resuming.')
                return dict(id=prior['id'], path='business_portfolio/' + prior['path'],
                            project_phase=prior['project_phase'], title=prior['title'], reused=True)
            receipts = accounts.completed_projects(account_id) if account_id else read_completions(repo)
            finished = next((entry for entry in receipts if entry.get('discovery_key') == discovery.key), None)
            if finished:
                if (finished.get('parent_project') != parent_project or
                        finished.get('niche_id', niche_meta['id']) != niche_meta['id']):
                    raise ValueError('The completed researched project belongs to another parent. Review it before resuming.')
                return dict(id=finished['id'], path=None, project_phase='complete', title=finished['title'], reused=True)
            matching = [record for record in data['records']
                        if record['niche_id'] == niche_meta['id'] and record['title'].casefold() == title.casefold()
                        and record.get('parent_project') == parent_project
                        and account_owner(record, by_id) == account_id]
            if len(matching) > 1:
                raise ValueError('More than one existing project matches this discovery.')
            if matching:
                prior = matching[0]
                return dict(id=prior['id'], path='business_portfolio/' + prior['path'],
                            project_phase=prior['project_phase'], title=prior['title'], reused=True)
        used = _reserved_project_ids(portfolio, data)
        prefixes = {row['id'].rsplit('-', 1)[0] for row in data['records'] if row['niche_id'] == niche_meta['id']}
        words = re.findall(r'[A-Za-z0-9]+', niche_meta['title'])
        prefix = next(iter(prefixes)) if len(prefixes) == 1 else ''.join(word[0] for word in words).upper()[:12]
        if not prefix or not prefix[0].isalpha():
            prefix = 'PROJ'
        number = max((int(ident.rsplit('-', 1)[1]) for ident in used
                      if ident.rsplit('-', 1)[0] == prefix), default=0) + 1
        while f'{prefix}-{number:03d}' in used:
            number += 1
        ident = f'{prefix}-{number:03d}'
        folder = niche / (ident.lower() + '-' + (_slug(title) or 'project'))
        if folder.exists():
            raise ValueError('The new project directory already exists; refresh and try again.')
        meta = dict(id=ident, title=title, schema_version=1, workflow_version=3,
                    project_phase='working_phase_1', draft=True,
                    niche_id=niche_meta['id'], niche_path=niche_meta['path'],
                    record_type='empty_project', origin='owner_created', priority='P2',
                    work_state='planned', commercial_validation='unvalidated',
                    evidence_basis='No product or market research has been performed yet.',
                    source_ids=[], parent_id=parent_project or account_id,
                    parent_project=parent_project, related_projects=[],
                    created_date=today.isoformat(), due_date=due.isoformat(), deadline_timezone='UTC',
                    next_action='Run Phase 1a research then Phase 1b verification in the same chat; paste the final verified record to advance to Phase 2.',
                    last_reviewed=_today(), execution_authorized=False, privacy='public',
                    research_verification={f'phase_{i}': 'unreviewed' for i in range(1, 4)},
                    delivery_window_days={'minimum': min(2, window_days), 'maximum': window_days})
        if account_id is not None and parent_project is None:
            meta['account_id'] = account_id
        body = f'''# {title}

## Project brief

This is an empty planning record in {niche_meta['title']}. Research a worthwhile product or supply an existing idea. No research, build, release or marketing work is claimed complete.

## Delivery window

Plan the complete project, including research, build, release and initial marketing, for approximately 2 days to 3 weeks. Select a feasible scope; record constraints and deferred opportunities explicitly.

## Phase 1 — Research

### Stage 1 — Product research

- [ ] Research buyer needs, alternatives, pricing, feasibility, product specification and acceptance tests.
- [ ] Verify the evidence and correct material weaknesses before release research.

### Stage 2 — Release research

- [ ] Research direct and adjacent compatible versions, destinations, fees, rights and eligibility.
- [ ] Verify the accepted matrix and reconcile the specification before marketing research.

### Stage 3 — Marketing research

- [ ] Research buyers, acquisition, content, channel rules, costs, assets and measurement.
- [ ] Verify the plan, reconcile earlier stages and check the shared delivery window.

## Phase 1b verification

- [ ] Independently recheck all three research stages with fresh evidence.
- [ ] Return the complete verified record; only all-approved GO advances.

## Phase 2 — Build and verify

- [ ] Build and test all accepted versions; record evidence, artifacts, URLs and progress.

## Phase 3 — Release execution

- [ ] Release every accepted version and record real customer access, submission and management URLs.

## Phase 4 — Marketing execution

- [ ] Perform the approved finite marketing plan, record placements and verify release and marketing evidence.

## Important data and URLs

No project URLs or operational data have been recorded yet. Keep useful non-sensitive links and facts here as they become known. Never store passwords, tokens, customer information or payment details.

## Progress and next action

Completed: empty planning record created. Remaining: all research and execution. Next: copy a Phase 1 prompt.
'''
        if income_model(meta) != PRODUCT:
            meta['evidence_basis'] = 'No income-opportunity research has been performed yet.'
            body = adaptive_draft_body(title, niche_meta['title'], meta)
        if discovery:
            from .project_update import validate_verified_research
            meta.update(project_phase='working_phase_2', draft=False, origin='integrated_discovery',
                        record_type='product_candidate' if income_model(meta) == PRODUCT else 'income_opportunity',
                        evidence_basis='Two-pass discovery with direct public source evidence.',
                        research_verdict='GO', research_verification=dict(discovery.checks),
                        platform_tags=list(discovery.platforms), discovery_key=discovery.key,
                        planning_cost_cad=discovery.cost_cad, priority=discovery.priority,
                        next_action='Execute the verified Phase 2 plan within existing authorization.',
                        phase_history=[dict(**{'from': 'working_phase_1'}, to='working_phase_2',
                                            actor='codex', workflow_version=3,
                                            at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                            research_run_id=discovery.run_id,
                                            evidence='Independent discovery passed the Phase 1 structural checks.')])
            body = discovery.body
            if getattr(discovery, 'execution_targets', None) is not None:
                meta['execution_targets'] = discovery.execution_targets
            if getattr(discovery, 'phase_plan', None) is not None:
                meta['phase_plan'] = discovery.phase_plan
            if discovery.estimated_effort_hours is not None:
                meta['estimated_effort_hours'] = discovery.estimated_effort_hours
                meta['effort_estimate_source'] = 'research'
            if discovery.deadline_rationale:
                meta['original_discovery_due_date'] = due.isoformat()
                body += '\n\n## Deadline planning rationale\n\n' + discovery.deadline_rationale + '\n'
            validate_verified_research(meta, meta, body)
        if instructions.strip():
            body += '\n\n## Owner-provided initial idea\n\n' + instructions.strip() + '\n'
        views = _view_snapshot(portfolio)
        folder.mkdir()
        try:
            (folder / 'work').mkdir()
            (folder / 'work' / '.gitkeep').write_text('', encoding='utf-8')
            (folder / 'project.md').write_text(_record_text(meta, body), encoding='utf-8', newline='\n')
            build_browser.build(portfolio)
        except Exception:
            shutil.rmtree(folder)
            _restore_views(views)
            raise
        return {'id': ident, 'path': (folder / 'project.md').relative_to(repo).as_posix(),
                'title': title, 'project_phase': meta['project_phase']}


def set_project_deadline(repo, selection, due_date, *, expected_sha256):
    """Save a calendar deadline while preserving all other fields and project work."""
    if not isinstance(due_date, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', due_date):
        raise ValueError('Enter a date as YYYY-MM-DD.')
    date.fromisoformat(due_date)
    _update_project_fields(repo, selection, expected_sha256,
                           {'due_date': due_date, 'deadline_timezone': 'UTC'})


def set_project_platform_tags(repo, selection, tags, *, expected_sha256):
    from .accounts import normalize_platform_tags
    _update_project_fields(repo, selection, expected_sha256, {'platform_tags': normalize_platform_tags(tags)})


def set_project_priority(repo, selection, priority, *, expected_sha256):
    if not isinstance(priority, str) or priority not in build_browser.PRIORITIES:
        raise ValueError('Choose an existing portfolio priority.')
    _update_project_fields(repo, selection, expected_sha256, {'priority': priority})


def set_project_effort(repo, selection, hours, *, expected_sha256):
    """Store an owner estimate, or clear it when effort is unknown."""
    if not isinstance(hours, str) or (hours and not re.fullmatch(r'\d{1,6}(?:\.\d{1,2})?', hours)):
        raise ValueError('Enter positive estimated hours with at most two decimal places, or leave blank.')
    value = float(hours) if hours else None
    if value is not None and not 0 < value <= 100000:
        raise ValueError('Estimated hours must be greater than zero and at most 100,000.')
    _update_project_fields(repo, selection, expected_sha256,
                           {'estimated_effort_hours': value, 'effort_estimate_source': 'owner' if value is not None else None})


def set_continuing_project(repo, selection, enabled, *, expected_sha256):
    def changes(_portfolio, meta):
        if not meta.get('parent_project'):
            raise ValueError('Select a subproject with a project parent.')
        return {'continues_after_parent': bool(enabled)}

    _update_project_fields(repo, selection, expected_sha256, changes)


def move_project(repo, selection, parent_id, *, accounts, expected_sha256):
    """Move a project logically within its niche while preserving its stable path."""
    from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy
    from business_portfolio.tools.project_workflow import phase_of

    def changes(portfolio, meta):
        projects = {row['id']: row for row in build_browser.load_portfolio(portfolio)['records']}
        franchises = accounts.list()
        parent_project = projects.get(parent_id)
        if parent_project and phase_of(parent_project) == 'complete':
            raise ValueError('Select an active project as the new parent.')
        for ident in (meta['id'], parent_id):
            if ident in projects and (portfolio / '.local/account_completions' / ident / 'completion.json').exists():
                raise ValueError('Resume pending completion before moving this project.')
        franchise_ids = {row['id'] for row in franchises}
        fields = {'parent_id': parent_id, 'parent_project': parent_id if parent_project else None,
                  'account_id': parent_id if parent_id in franchise_ids else None}
        previous = meta.get('parent_id', meta.get('parent_project') or meta.get('account_id'))
        if previous == parent_id:
            return {}
        projects[meta['id']] = dict(meta, **fields)
        FranchiseHierarchy([*projects.values(), *accounts.private_hierarchy_records()], franchises)
        history = meta.get('relocation_history', [])
        if not isinstance(history, list):
            raise ValueError('The relocation history is invalid. Review it before moving this project.')
        fields['relocation_history'] = [*history, {'from': previous, 'to': parent_id,
                                        'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}]
        return fields

    _update_project_fields(repo, selection, expected_sha256, changes)


def apply_management_priority(repo, account_id, update):
    """Apply a verified priority change only while its ownership and baseline match."""
    from business_portfolio.tools.project_ownership import account_owner

    repo = Path(repo).resolve(strict=True)
    records = build_browser.load_portfolio(repo / 'business_portfolio')['records']
    record = next((row for row in records if row['id'] == update.project_id), None)
    if not record:
        raise ValueError('The project selected for reprioritization is no longer active.')
    path = repo / 'business_portfolio' / record['path']
    expected = hashlib.sha256(path.read_bytes()).hexdigest()

    def changes(portfolio, meta):
        by_id = {row['id']: row for row in build_browser.load_portfolio(portfolio)['records']}
        if (meta['id'] != update.project_id or meta.get('privacy') != 'public'
                or account_owner(meta, by_id) != account_id):
            raise ValueError('The project ownership changed before reprioritization.')
        if meta['priority'] == update.after:
            return {}
        if meta['priority'] != update.before:
            raise ValueError('The project priority changed before reprioritization.')
        return {'priority': update.after}

    _update_project_fields(repo, path, expected, changes)


def _update_project_fields(repo, selection, expected_sha256, fields):
    from .project_lifecycle import record_path
    repo = Path(repo).resolve(strict=True)
    portfolio = repo / 'business_portfolio'
    with _single_writer(portfolio):
        path = record_path(repo, selection)
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != expected_sha256:
            raise ValueError('The project changed. Reopen the editor and try again.')
        meta, _ = build_browser.parse_project(original.decode('utf-8'), str(path))
        if meta.get('project_phase') == 'complete':
            raise ValueError('Reopen this finished project before editing its planning fields.')
        if callable(fields):
            fields = fields(portfolio, meta)
            if not fields:
                return
        if 'due_date' in fields and fields['due_date'] != meta.get('due_date'):
            history = meta.setdefault('deadline_history', [])
            if not isinstance(history, list):
                raise ValueError('The project deadline history is invalid; review the record first.')
            history.append({'previous_due_date': meta.get('due_date'), 'due_date': fields['due_date'],
                            'timezone': 'UTC', 'actor': 'owner',
                            'changed_at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
        if 'estimated_effort_hours' in fields and fields['estimated_effort_hours'] != meta.get('estimated_effort_hours'):
            history = meta.setdefault('effort_estimate_history', [])
            if not isinstance(history, list):
                raise ValueError('The project effort history is invalid; review the record first.')
            history.append({'previous_hours': meta.get('estimated_effort_hours'),
                            'estimated_hours': fields['estimated_effort_hours'], 'actor': 'owner',
                            'changed_at': datetime.now(timezone.utc).isoformat(timespec='seconds')})
        meta.update(fields)
        lines = original.splitlines(keepends=True)
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == b'---')
        replacement = ('---\n' + json.dumps(meta, ensure_ascii=False, indent=2) + '\n---\n').encode('utf-8')
        views = _view_snapshot(portfolio)
        _backup_record(portfolio, meta['id'], original)
        _atomic_bytes(path, replacement + b''.join(lines[end + 1:]))
        try:
            build_browser.build(portfolio)
        except Exception:
            _atomic_bytes(path, original)
            _restore_views(views)
            raise


def create_niche(repo, selection, title: str) -> dict:
    """Create one child niche under the selected niche, with a new stable ID."""
    repo = Path(repo).resolve(strict=True)
    portfolio = repo / 'business_portfolio'
    title = _title(title)
    slug = _slug(title)
    if not slug or not build_browser.safe_niche(slug):
        raise ValueError('Choose a niche name that produces a safe, non-reserved folder name.')
    with _single_writer(portfolio):
        parent, parent_meta = _niche(repo, selection)
        target = parent / slug
        if target.exists() or target.is_symlink():
            raise ValueError('A folder with that niche name already exists.')
        meta = dict(id='N-' + uuid.uuid4().hex, title=title, parent=parent_meta['id'],
                    path=parent_meta['path'] + '/' + slug, priority=999, working=False)
        views = _view_snapshot(portfolio)
        target.mkdir()
        try:
            (target / 'NICHE.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
            build_browser.build(portfolio)
        except Exception:
            shutil.rmtree(target)
            _restore_views(views)
            raise
        return {'id': meta['id'], 'path': target.relative_to(repo).as_posix(), 'title': title}


def _completion_recovery_links(repo, receipt, project, recovered):
    """Keep retained artifact and evidence references valid after a local move."""
    retained = dict(receipt, recovery_project=recovered.relative_to(repo).as_posix(),
                    artifact_directory=(recovered.parent / 'work').relative_to(repo).as_posix())
    proof = receipt.get('outcome_evidence')
    if proof is not None:
        if not isinstance(proof, dict) or not isinstance(proof.get('path'), str):
            raise ValueError('The completion evidence reference is invalid; review it before moving the project.')
        source_work = PurePosixPath((project.parent / 'work').relative_to(repo).as_posix())
        try:
            relative = PurePosixPath(proof['path']).relative_to(source_work)
        except ValueError as error:
            raise ValueError('The completion evidence is outside the source project work folder.') from error
        if not relative.parts or '..' in relative.parts or '\\' in proof['path']:
            raise ValueError('The completion evidence reference is unsafe.')
        retained['outcome_evidence'] = dict(proof,
            original_path=proof.get('original_path', proof['path']),
            path=(recovered.parent / 'work' / Path(*relative.parts)).relative_to(repo).as_posix())
    return retained


def _relocated_receipt(repo, project, recovered, meta, original_bytes):
    """Prepare a receipt update before moving its source; preserve legacy details."""
    completion = repo / 'business_portfolio/completed_projects' / (meta['id'] + '.json')
    if meta.get('project_phase') != 'complete' or not (completion.exists() or completion.is_symlink()):
        return None
    if not completion.is_file() or build_browser.linked_input(completion):
        raise ValueError('The finished-project receipt is unsafe.')
    receipt_bytes = completion.read_bytes()
    receipt = json.loads(receipt_bytes.decode('utf-8'))
    if (not isinstance(receipt, dict) or receipt.get('id') != meta['id'] or
            receipt.get('source_project') != project.relative_to(repo).as_posix()):
        raise ValueError('The finished-project receipt belongs to another source record.')
    retained = _completion_recovery_links(repo, receipt, project, recovered)
    retained.setdefault('completed_record', original_bytes.decode('utf-8'))
    retained.setdefault('completed_record_sha256', hashlib.sha256(original_bytes).hexdigest())
    for key in ('niche_id', 'niche_path', 'parent_id', 'parent_project', 'platform_tags',
                'created_date', 'due_date', 'deadline_timezone', 'priority'):
        if key in meta:
            retained.setdefault(key, meta[key])
    return completion, receipt_bytes, (json.dumps(retained, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def delete_niche(repo, selection, *, accounts=None) -> dict:
    """Move a selected niche subtree out of the active tree into recovery storage.

The UI confirms the subtree removal before calling this. Existing completion
receipts and historical archives remain independent and untouched.
"""
    repo = Path(repo).resolve(strict=True)
    portfolio = repo / 'business_portfolio'
    with _single_writer(portfolio):
        niche, meta = _niche(repo, selection)
        data = build_browser.load_portfolio(portfolio)
        prefix = meta['path'] + '/'
        removed_niches = {row['id'] for row in data['niches']
                          if row['path'] == meta['path'] or row['path'].startswith(prefix)}
        if accounts and any(row['niche_id'] in removed_niches for row in accounts.list()):
            raise ValueError('This niche contains franchises and cannot be deleted. '
                             'Moving franchises between niches is not supported; keep this niche to preserve their data.')
        removed = {row['id'] for row in data['records'] if row['niche_path'] == meta['path'] or row['niche_path'].startswith(prefix)}
        referring = [row['id'] for row in data['records'] if row['id'] not in removed and
                     (row.get('parent_project') in removed or removed.intersection(row.get('related_projects', [])))]
        if referring:
            raise ValueError('Other projects still reference this niche\'s projects: ' + ', '.join(sorted(referring)) + '. Resolve those links before deleting the niche.')
        list(build_browser.walk_files(niche))
        trash_root = _local_folder(portfolio, 'deleted_niches')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        trash = trash_root / (stamp + '-' + uuid.uuid4().hex[:8] + '-' + niche.name)
        views = _view_snapshot(portfolio)
        original = niche.relative_to(repo).as_posix()
        receipts = []
        for row in data['records']:
            if row['id'] not in removed:
                continue
            project = context_path(repo, portfolio / row['path'])
            raw = project.read_bytes()
            project_meta, _ = build_browser.parse_project(raw.decode('utf-8'), str(project))
            retained = _relocated_receipt(repo, project, trash / project.relative_to(niche), project_meta, raw)
            if retained is not None:
                receipts.append(retained)
        os.replace(niche, trash)
        try:
            for receipt, _before, after in receipts:
                _atomic_bytes(receipt, after)
            build_browser.build(portfolio)
        except Exception:
            os.replace(trash, niche)
            for receipt, before, _after in receipts:
                _atomic_bytes(receipt, before)
            _restore_views(views)
            raise
        return {'id': meta['id'], 'path': original, 'trash_path': trash.relative_to(repo).as_posix(),
                'project_ids': sorted(removed)}

def delete_project(repo, selection, *, expected_sha256: str | None = None, accounts=None) -> dict:
    """Move only a selected project directory, with work/, into local recovery."""
    from .project_lifecycle import record_path
    repo = Path(repo).resolve(strict=True)
    portfolio = repo / 'business_portfolio'
    with _single_writer(portfolio):
        project = record_path(repo, selection)
        if project.name != 'project.md':
            raise ValueError('Select a current project.md inside its own project folder.')
        folder = project.parent
        niche, niche_meta = _niche(repo, folder.parent.relative_to(repo).as_posix())
        if folder == niche or folder.is_symlink() or build_browser.linked_input(folder):
            raise ValueError('The project folder is unsafe.')
        if (folder / '.project-phase.lock').exists():
            raise ValueError('Another worker is editing this project; stop or finish it before deletion.')
        original_bytes = project.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(original_bytes).hexdigest() != expected_sha256:
            raise ValueError('The project changed after confirmation. Review it and try again.')
        meta, _ = build_browser.parse_project(original_bytes.decode('utf-8'), str(project))
        if accounts and any(row.get('parent_id') == meta['id'] for row in accounts.list(meta['niche_id'])):
            raise ValueError('Move the subfranchises before deleting their parent project.')
        if (portfolio / '.local/account_completions' / meta['id'] / 'completion.json').exists():
            raise ValueError('Resume the pending account completion before deleting the project.')
        if meta['niche_id'] != niche_meta['id'] or meta['niche_path'] != niche_meta['path']:
            raise ValueError('Project does not belong to the selected niche.')
        records = build_browser.load_portfolio(portfolio)['records']
        if not any(row['id'] == meta['id'] for row in records):
            raise ValueError('Project is not in the active portfolio.')
        referring = [row['id'] for row in records
                     if row['id'] != meta['id'] and
                     (row.get('parent_project') == meta['id'] or
                      meta['id'] in row.get('related_projects', []))]
        if referring:
            raise ValueError('Other projects still reference this project: ' +
                             ', '.join(sorted(referring)) + '. Resolve those links before deleting.')
        for _ in build_browser.walk_files(folder):
            pass
        trash_root = _local_folder(portfolio, 'deleted_projects')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        trash = trash_root / (stamp + '-' + uuid.uuid4().hex[:8] + '-' + folder.name)
        views = _view_snapshot(portfolio)
        original = project.relative_to(repo).as_posix()
        retained = _relocated_receipt(repo, project, trash / 'project.md', meta, original_bytes)
        if project.read_bytes() != original_bytes:
            raise ValueError('The project changed during deletion. Review it and try again.')
        os.replace(folder, trash)
        try:
            if retained is not None:
                _atomic_bytes(retained[0], retained[2])
            build_browser.build(portfolio)
        except Exception:
            os.replace(trash, folder)
            if retained is not None:
                _atomic_bytes(retained[0], retained[1])
            _restore_views(views)
            raise
        return {'id': meta['id'], 'title': meta['title'],
                'path': original, 'trash_path': trash.relative_to(repo).as_posix()}
