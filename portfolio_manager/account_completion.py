"""Recoverable completion of account-owned work across the catalog and local DB."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

from business_portfolio.tools import build_browser
from .project_management import _atomic_bytes, _local_folder
from .workspace import context_path


def installed_accounts(repo, state=None):
    from .accounts import Accounts
    from .coordinator import Coordinator
    state = Path(state or Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'CodexDesktopAssistant')
    database = state / 'portfolio-manager/coordinator.sqlite3'
    if not database.is_file():
        raise ValueError('Open Portfolio Manager with the account database before completing account work.')
    return Accounts(Coordinator(repo, database))


def _write(path, data):
    _atomic_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def _move_to_recovery(source, backup):
    os.replace(source, backup)


def complete_locked(repo, path, meta, owner, receipt, updated, accounts, *, expected_sha256):
    """Called with the catalog writer lock held, after phase evidence validation."""
    portfolio = repo / 'business_portfolio'
    if path.name != 'project.md' or not (path.parent / 'work').is_dir():
        raise ValueError('Account completion requires a canonical project folder.')
    account = accounts.get(owner)
    if not account or account['niche_id'] != meta['niche_id']:
        raise ValueError('The owning account is unavailable in this local portfolio.')
    for _ in build_browser.walk_files(path.parent):
        pass
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError('The account project changed while preparing its completion.')
    storage = _local_folder(portfolio, 'account_completions', meta['id'])
    journal = storage / 'completion.json'
    if journal.is_file():
        raise ValueError('A completion is already recorded. Resume it with recover-account-completion.')
    if (storage / 'original').exists():
        raise ValueError('Completion recovery already contains original files.')
    data = dict(receipt, account_id=owner, parent_project=meta.get('parent_project'),
                original_sha256=expected_sha256,
                completed_record=updated)
    destination = meta.get('parent_project') or owner
    relocations = [{'id': row['id'], 'from': meta['id'], 'to': destination}
                   for row in accounts.list(meta['niche_id']) if row.get('parent_id') == meta['id']]
    if relocations:
        data['franchise_relocations'] = relocations
    _write(journal, data)
    return finish_locked(repo, meta['id'], accounts)


def finish_locked(repo, project_id, accounts):
    """Replay a prepared completion without duplicating its account history."""
    if not isinstance(project_id, str) or not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id):
        raise ValueError('Provide a valid account project ID.')
    portfolio = repo / 'business_portfolio'
    folder = _local_folder(portfolio, 'account_completions', project_id)
    journal = folder / 'completion.json'
    if not journal.is_file() or build_browser.linked_input(journal):
        raise ValueError('No safe account completion journal found.')
    data = json.loads(journal.read_text(encoding='utf-8'))
    if data.get('id') != project_id or data.get('project_phase') != 'complete':
        raise ValueError('Invalid account completion journal identity.')
    relative = Path(data['source_project'])
    source = repo / relative
    backup = folder / 'original'
    if (relative.is_absolute() or '..' in relative.parts or source.name != 'project.md' or
            not source.is_relative_to(portfolio / 'niches')):
        raise ValueError('Invalid source path in completion journal.')
    if backup.exists() and source.parent.exists():
        raise ValueError('Both the active and recovery project directories exist. Review before resuming.')
    if backup.exists():
        prior = backup / 'project.md'
        if build_browser.linked_input(backup) or build_browser.linked_input(prior):
            raise ValueError('Unsafe account project recovery path.')
    else:
        prior = context_path(repo, source)
        if not build_browser.project_record_path(prior):
            raise ValueError('The recovery source is not a canonical project.')
        records = build_browser.load_portfolio(portfolio)['records']
        from business_portfolio.tools.project_ownership import account_owner
        by_id = {record['id']: record for record in records}
        if project_id not in by_id or account_owner(by_id[project_id], by_id) != data['account_id']:
            raise ValueError('The project ownership changed before account completion.')
        if any(record.get('parent_project') == project_id or project_id in record['related_projects']
               for record in records):
            raise ValueError('Finish nested projects and resolve active references before absorbing this project.')
        planned = {move['id'] for move in data.get('franchise_relocations', ())}
        if any(row.get('parent_id') == project_id and row['id'] not in planned for row in accounts.list()):
            raise ValueError('A subfranchise was added after completion was prepared. Review the recovery journal.')
    if hashlib.sha256(prior.read_bytes()).hexdigest() != data['original_sha256']:
        raise ValueError('The source record changed after the account completion was prepared.')
    # Commit the account outcome before removing the project from the tree.
    # A retry after either commit verifies the same record and event ID.
    accounts.record_event(data['account_id'], 'completed:' + project_id, 'project_completed', data,
                          relocations=data.get('franchise_relocations', ()))
    if not backup.exists():
        _move_to_recovery(source.parent, backup)
    build_browser.build(portfolio)
    return {'id': project_id, 'account_id': data['account_id'], 'project_phase': 'complete',
            'snapshot': str(journal), 'recovery': str(backup)}
