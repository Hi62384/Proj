"""Plan the conversion of the active catalog into the shallow income taxonomy."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
from uuid import uuid4

from business_portfolio.tools import build_browser
from business_portfolio.tools.income_models import income_model
from business_portfolio.tools.income_taxonomy import IDENTITY_SOURCES, TAXONOMY, destination
from .project_lifecycle import _single_writer
from .project_management import _atomic_bytes, _local_folder, _restore_views, _view_snapshot

CROSSWALK = 'INCOME_NICHE_MIGRATION.json'


def _write_json(path, data):
    _atomic_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def _inventory(root):
    """Read every file, including hidden files and work artifacts. Reject aliases."""
    if build_browser.linked_input(root):
        raise ValueError(f'Linked directory refused: {root}')
    files = {}
    directories = set()
    for directory, names, filenames in os.walk(root, followlinks=False):
        base = Path(directory)
        for name in names + filenames:
            path = base / name
            if build_browser.linked_input(path):
                raise ValueError(f'Linked input refused: {path}')
        directories.update((base / name).relative_to(root).as_posix() for name in names)
        for name in filenames:
            path = base / name
            with path.open('rb') as source:
                files[path.relative_to(root).as_posix()] = hashlib.file_digest(source, 'sha256').hexdigest()
    return files, sorted(directories)


def plan(portfolio: Path) -> dict:
    catalog = build_browser.load_portfolio(portfolio)
    old = {node['path']: node for node in catalog['niches']}
    niche_crosswalk = []
    focused = set()
    for path, node in sorted(old.items()):
        try:
            target = destination(path)
        except KeyError as error:
            raise ValueError(f'No reviewed destination for niche {path}.') from error
        niche_crosswalk.append({'old_path': path, 'old_id': node['id'], 'new_path': target})
        if node['working']:
            focused.add(target)
            focused.add(target.split('/')[0])

    niches = []
    by_path = {}
    for index, (category, (title, branches)) in enumerate(TAXONOMY.items(), start=1):
        for priority, (path, label) in enumerate([(category, title), *(
                (f'{category}/{slug}', name) for slug, name in branches.items())]):
            existing = old.get(IDENTITY_SOURCES.get(path, path), old.get(path))
            ident = existing['id'] if existing else 'N-income-' + path.replace('/', '--')
            parent = by_path[category]['id'] if priority else None
            row = dict(id=ident, title=label, path=path, parent=parent, working=path in focused,
                       priority=priority or index, description=label)
            niches.append(row)
            by_path[path] = row
    if len({node['id'] for node in niches}) != len(niches):
        raise ValueError('Destination niche IDs collide.')
    for row in niche_crosswalk:
        row['new_id'] = by_path[row['new_path']]['id']

    projects = []
    used_paths = set()
    for record in catalog['records']:
        current = PurePosixPath(record['path'])
        suffix = current.relative_to(PurePosixPath('niches') / record['niche_path'])
        target = destination(record['niche_path'])
        moved = (PurePosixPath('niches') / target / suffix).as_posix()
        if moved.casefold() in used_paths:
            raise ValueError(f'Project destinations collide at {moved}.')
        used_paths.add(moved.casefold())
        old_model = income_model(record)
        new_model = income_model({'niche_path': target})
        if old_model != new_model:
            raise ValueError(f"{record['id']} would change its income model. Review before migrating.")
        projects.append(dict(id=record['id'], old_path=current.as_posix(), new_path=moved,
                             old_niche_id=record['niche_id'], new_niche_id=by_path[target]['id'],
                             new_niche_path=target, sha256=record['content_sha256'],
                             old_income_model=old_model, new_income_model=new_model))
    return dict(schema_version=1, niches=niches, niche_crosswalk=niche_crosswalk, projects=projects)


def _stage(portfolio, staged, report, inventory):
    live = portfolio / 'niches'
    metadata = {row['old_path'] + '/NICHE.json' for row in report['niche_crosswalk']}
    accounted = set(metadata)
    for node in report['niches']:
        folder = staged / node['path']
        folder.mkdir(parents=True, exist_ok=True)
        _write_json(folder / 'NICHE.json', node)
    for row in report['projects']:
        old_rel = PurePosixPath(row['old_path']).relative_to('niches')
        new_rel = PurePosixPath(row['new_path']).relative_to('niches')
        old_file, new_file = live / old_rel, staged / new_rel
        if old_file.name == 'project.md':
            prefix = old_rel.parent.as_posix() + '/'
            accounted.update(name for name in inventory if name.startswith(prefix))
            new_file.parent.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(old_file.parent, new_file.parent)
            copied, _ = _inventory(new_file.parent)
            expected = {name[len(prefix):]: digest for name, digest in inventory.items()
                        if name.startswith(prefix)}
            if copied != expected:
                raise ValueError(f"{row['id']} artifacts changed during staging.")
        else:
            accounted.add(old_rel.as_posix())
            new_file.parent.mkdir(parents=True, exist_ok=True)
        raw = old_file.read_bytes()
        if hashlib.sha256(raw).hexdigest() != row['sha256']:
            raise ValueError(f"{row['id']} changed during migration.")
        meta, _ = build_browser.parse_project(raw.decode('utf-8'), str(old_file))
        meta.update(niche_id=row['new_niche_id'], niche_path=row['new_niche_path'])
        lines = raw.splitlines(keepends=True)
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == b'---')
        header = ('---\n' + json.dumps(meta, ensure_ascii=False, indent=2) + '\n---\n').encode('utf-8')
        _atomic_bytes(new_file, header + b''.join(lines[end+1:]))
    unexpected = sorted(set(inventory) - accounted)
    if unexpected:
        raise ValueError('Unmapped files need review: ' + ', '.join(unexpected[:10]))


def apply(portfolio: Path) -> Path:
    """Stage and validate before committing a directory swap with an original backup."""
    portfolio = portfolio.resolve(strict=True)
    live, crosswalk = portfolio / 'niches', portfolio / CROSSWALK
    with _single_writer(portfolio):
        if crosswalk.exists():
            raise ValueError('The income taxonomy migration has already been applied.')
        report = plan(portfolio)
        before = _inventory(live)
        run = _local_folder(portfolio, 'income-taxonomy', uuid4().hex)
        staged, original = run / 'staged', run / 'original'
        _write_json(run / 'plan.json', report)
        _stage(portfolio, staged, report, before[0])
        after = _inventory(staged)
        _write_json(run / 'inventories.json', {'original': before, 'migrated': after})
        views = _view_snapshot(portfolio)
        if _inventory(live) != before:
            raise ValueError('The active niche tree changed during staging. Run the dry run again.')
        os.rename(live, original)
        try:
            os.rename(staged, live)
            build_browser.build(portfolio)
            _write_json(crosswalk, report)
        except BaseException:
            if live.exists():
                os.rename(live, staged)
            os.rename(original, live)
            _restore_views(views)
            raise
        return run


def rollback(portfolio: Path, run: Path):
    """Restore a verified backup only if the migrated tree has not been edited."""
    portfolio = portfolio.resolve(strict=True)
    run = run.resolve(strict=True)
    recovery = _local_folder(portfolio, 'income-taxonomy').resolve(strict=True)
    if run.parent != recovery or build_browser.linked_input(run):
        raise ValueError('Select a migration backup from this portfolio.')
    live, crosswalk = portfolio / 'niches', portfolio / CROSSWALK
    original = run / 'original'
    with _single_writer(portfolio):
        inventory = json.loads((run / 'inventories.json').read_text(encoding='utf-8'))
        views = _view_snapshot(portfolio)
        before = _inventory(original)
        if list(before) != inventory['original']:
            raise ValueError('The original backup changed. Review before restoring.')
        if live.exists():
            if list(_inventory(live)) != inventory['migrated']:
                raise ValueError('The active tree has changed. Reconcile those edits before rollback.')
            os.rename(live, run / 'rolled-back')
        try:
            os.rename(original, live)
            build_browser.build(portfolio)
            crosswalk.unlink(missing_ok=True)
        except BaseException:
            if live.exists():
                os.rename(live, original)
            if (run / 'rolled-back').exists():
                os.rename(run / 'rolled-back', live)
            _restore_views(views)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--portfolio', type=Path, default=Path('business_portfolio'))
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument('--apply', action='store_true')
    operation.add_argument('--rollback', type=Path, metavar='BACKUP')
    args = parser.parse_args()
    if args.apply:
        print(apply(args.portfolio))
    elif args.rollback:
        rollback(args.portfolio, args.rollback)
    else:
        print(json.dumps(plan(args.portfolio), ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
