"""Seed new local portfolios and verify backups before Git untracking."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def _ordinary(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if path.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError(f'Linked path refused: {path}')


def _safe_path(root, name):
    parts = name.split('/')
    if not parts or any(not part or part in ('.', '..') or ':' in part or '\\' in part for part in parts):
        raise ValueError('Unsafe backup path.')
    path = root.joinpath(*parts)
    for parent in (path, *path.parents):
        _ordinary(parent)
        if parent == root:
            break
    return path


def initialize_niches(portfolio):
    """Seed only new hierarchies, never recreate edited/deleted niches."""
    portfolio = Path(portfolio)
    template = portfolio / 'templates/default_niches.json'
    if not template.is_file():
        return False
    root = portfolio / 'niches'
    _ordinary(root)
    root.mkdir(exist_ok=True)
    marker = root / '.local-initialized'
    _ordinary(marker)
    if marker.exists():
        return False
    if any(path.name != '.gitignore' for path in root.iterdir()):
        marker.touch()
        return False
    rows = json.loads(template.read_text(encoding='utf-8'))
    if not isinstance(rows, list) or len(rows) != 24:
        raise ValueError('Invalid default niche definitions.')
    for row in rows:
        name = row['path']
        if not re.fullmatch(r'[a-z0-9-]+(?:/[a-z0-9-]+)?', name):
            raise ValueError('Invalid default niche path.')
        folder = _safe_path(root, name)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / 'NICHE.json').open('x', encoding='utf-8') as handle:
            json.dump(row, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
    marker.touch()
    return True


def _digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _scan(root):
    _ordinary(root)
    if not root.is_dir():
        raise ValueError('The niche directory does not exist.')
    result = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        folder = Path(folder)
        for name in dirs:
            _ordinary(folder / name)
        for name in files:
            path = folder / name
            _ordinary(path)
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError(f'Nonregular file refused: {path}')
            result[path.relative_to(root).as_posix()] = _digest(path)
    return result


def backup_niches(portfolio, destination):
    portfolio = Path(portfolio).resolve()
    destination = Path(destination).absolute()
    if destination.resolve().is_relative_to(portfolio.parent):
        raise ValueError('Choose a backup directory outside the Git repository.')
    if destination.exists():
        raise FileExistsError('Choose a new backup directory.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    source = portfolio / 'niches'
    expected = _scan(source)
    with tempfile.TemporaryDirectory(prefix='.portfolio-backup-', dir=destination.parent) as temp:
        staging = Path(temp) / 'backup'
        staging.mkdir()
        target = staging / 'niches'
        shutil.copytree(source, target)
        if _scan(target) != expected or _scan(source) != expected:
            raise ValueError('Backup verification failed or source changed. Stop work and retry.')
        (staging / 'manifest.json').write_text(json.dumps(expected, indent=2, ensure_ascii=False), encoding='utf-8')
        staging.rename(destination)
    return len(expected)


def restore_niches(portfolio, backup):
    portfolio = Path(portfolio).resolve()
    backup = Path(backup).absolute()
    _ordinary(backup)
    manifest_path = backup / 'manifest.json'
    _ordinary(manifest_path)
    expected = json.loads(manifest_path.read_text(encoding='utf-8'))
    source = backup / 'niches'
    if _scan(source) != expected:
        raise ValueError('Backup is incomplete or has changed.')
    root = portfolio / 'niches'
    _ordinary(root)
    root.mkdir(exist_ok=True)
    missing = []
    for name, digest in expected.items():
        if name in ('.gitignore', '.local-initialized'):
            continue
        source_file = _safe_path(source, name)
        target = _safe_path(root, name)
        if target.exists():
            if not target.is_file() or _digest(target) != digest:
                raise ValueError(f'Existing file differs; resolve manually before restoring: {name}')
        else:
            missing.append((source_file, target, digest))
    for source_file, target, digest in missing:
        target.parent.mkdir(parents=True, exist_ok=True)
        with source_file.open('rb') as src, target.open('xb') as dst:
            shutil.copyfileobj(src, dst)
        if _digest(target) != digest:
            raise ValueError(f'Restored file verification failed: {target}')
    return len(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('backup', 'restore', 'initialize'))
    parser.add_argument('--portfolio', type=Path, default=ROOT)
    parser.add_argument('--destination', type=Path)
    args = parser.parse_args()
    if args.action == 'initialize':
        initialize_niches(args.portfolio)
    elif args.action == 'backup':
        destination = args.destination or (Path.home() / 'PortfolioManagerBackups' /
            datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f'))
        count = backup_niches(args.portfolio, destination)
        print(f'Verified {count} files in {destination}')
    else:
        if args.destination is None:
            parser.error('restore requires --destination pointing at the verified backup')
        print(f'Restored {restore_niches(args.portfolio, args.destination)} missing files.')


if __name__ == '__main__':
    main()
