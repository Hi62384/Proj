"""Owner-selected, bounded attachments and record-owned reply files.

Only explicit attachments enter hosted Codex. Local filenames are never read
from model instructions, and generated files never execute automatically.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import zipfile

from business_portfolio.tools.build_browser import linked_input, parse_project
from portfolio_autopilot.codex_relay.config import safe_path
from .project_lifecycle import record_path
from .runner import SENSITIVE_TEXT, _ensure_private_dir, _ordinary_directory
from .workspace import account_selection_id, context_path

MAX_FILES = 8
MAX_FILE = 8 * 1024 * 1024
MAX_TOTAL = 20 * 1024 * 1024
MAX_TEXT = 180_000
TEXT_TYPES = {'.txt', '.md', '.csv', '.tsv', '.json', '.xml', '.html', '.css',
              '.py', '.js', '.ts', '.cs', '.cpp', '.h', '.java', '.sql', '.yaml',
              '.yml', '.toml', '.ini', '.rst', '.log', '.svg'}
IMAGE_TYPES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif'}
SUPPORTED = TEXT_TYPES | IMAGE_TYPES | {'.pdf', '.docx', '.xlsx'}
OUTPUT_TOOL = {'type': 'function', 'name': 'portfolio_chat_output',
               'description': 'Create a local UTF-8 reply attachment for the owner, not an official project or external action.',
               'inputSchema': {'type': 'object', 'properties': {
                   'name': {'type': 'string'}, 'content': {'type': 'string'}},
                   'required': ['name', 'content'], 'additionalProperties': False}}


def _checked_dir(path, base, create):
    if create:
        return _ensure_private_dir(path, base)
    if not _ordinary_directory(base):
        return None
    current = base
    for part in path.relative_to(base).parts:
        current = current / part
        if not _ordinary_directory(current):
            return None
    return current


def record_chat_root(coordinator, selection, *, create=False):
    """Use the current record folder; legacy loose records get a unique sidecar."""
    from .private_projects import PrivateProjects, private_project_id
    private = coordinator.db_path.parent
    account = account_selection_id(selection)
    private_id = private_project_id(selection)
    if account:
        with coordinator._database() as db:
            row = db.execute('SELECT 1 FROM income_accounts WHERE id=?', (account,)).fetchone()
        if not row:
            raise ValueError('The franchise is unavailable.')
        return _checked_dir(private / 'franchises' / account / '.chat', private, create)
    if private_id:
        if create:
            root = PrivateProjects(coordinator).work_folder(private_id)
            return _checked_dir(root / '.chat', root, True)
        with coordinator._database() as db:
            row = db.execute('SELECT state FROM private_account_projects WHERE id=?', (private_id,)).fetchone()
        if not row:
            return None
        for key in (('private-project-recovery', 'private-project-work') if row['state'] == 'complete' else
                    ('private-project-work', 'private-project-recovery')):
            root = _checked_dir(private / key / private_id / '.chat', private, False)
            if root is not None:
                return root
        return None
    path = context_path(coordinator.repo, selection)
    if path.is_dir():
        if not path.is_relative_to(coordinator.niches) or not (path / 'NICHE.json').is_file():
            raise ValueError('Select a portfolio record or subniche.')
        return _checked_dir(path / '.chat', path, create)
    record = record_path(coordinator.repo, selection)
    if record.name == 'project.md':
        return _checked_dir(record.parent / '.chat', record.parent, create)
    meta, _ = parse_project(record.read_text(encoding='utf-8'))
    ident = meta['id']
    if not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', ident):
        raise ValueError('Invalid project identity.')
    return _checked_dir(record.parent / '.chat-legacy' / ident, record.parent, create)


def turn_folder(coordinator, selection, turn_id, *, create=False):
    if not isinstance(turn_id, str) or not re.fullmatch('[0-9a-f]{32}', turn_id):
        raise ValueError('Invalid attachment turn identity.')
    root = record_chat_root(coordinator, selection, create=create)
    if root is None:
        return None
    return _checked_dir(root / turn_id, root, create)


def _filename(name, allowed):
    if not isinstance(name, str):
        raise ValueError('Invalid attachment filename.')
    if Path(name).name != name or '/' in name or '\\' in name:
        raise ValueError('Use only a filename, not a path.')
    if (not name or len(name) > 160 or name.startswith('.') or
            name.casefold().startswith(('credentials', 'auth.json', 'secret', 'id_rsa'))):
        raise ValueError('Protected or invalid attachment name.')
    if Path(name).suffix.lower() not in allowed:
        raise ValueError('Unsupported attachment type: ' + Path(name).suffix)
    return name


def _bounded_read(path):
    if linked_input(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('Choose an ordinary, unlinked attachment.')
    with path.open('rb') as stream:
        raw = stream.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise ValueError('Each attachment must be at most 8 MiB.')
    return raw


def capture_inputs(coordinator, selection, turn_id, attachments):
    if not isinstance(attachments, (list, tuple)) or len(attachments) > MAX_FILES:
        raise ValueError('Attach at most eight files per message.')
    if not attachments:
        return []
    folder = turn_folder(coordinator, selection, turn_id, create=True)
    inputs = _ensure_private_dir(folder / 'inputs', folder)
    entries, total = [], 0
    try:
        for index, attachment in enumerate(attachments):
            if not isinstance(attachment, dict):
                raise ValueError('Invalid attachment.')
            name = _filename(attachment.get('name'), SUPPORTED)
            raw = attachment.get('data')
            if raw is None:
                source_path = attachment.get('path')
                if not isinstance(source_path, (str, Path)):
                    raise ValueError('Missing attachment path.')
                source = Path(source_path).absolute()
                # The owner selected this exact input. Never follow linked parents.
                if any(linked_input(p) for p in (source, *source.parents)):
                    raise ValueError('Linked attachment paths are not supported.')
                raw = _bounded_read(source)
            if not isinstance(raw, bytes) or len(raw) > MAX_FILE:
                raise ValueError('Each attachment must be at most 8 MiB.')
            total += len(raw)
            if total > MAX_TOTAL:
                raise ValueError('Attachments may total at most 20 MiB.')
            stored = f'{index+1:02d}-' + name
            path = safe_path(inputs, stored)
            with path.open('xb') as stream:
                stream.write(raw)
            entries.append({'name': name, 'file': stored, 'sha256': hashlib.sha256(raw).hexdigest()})
        return entries
    except BaseException:
        # Only remove files in this newly allocated input directory.
        shutil.rmtree(inputs, ignore_errors=True)
        raise


def _zip_budget(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if len(archive.infolist()) > 4000 or sum(x.file_size for x in archive.infolist()) > 40 * 1024 * 1024:
            raise ValueError('The document expands beyond the supported size.')


def _extract_text(raw, suffix):
    if suffix in TEXT_TYPES:
        text = raw.decode('utf-8-sig')
    elif suffix == '.pdf':
        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted or len(pdf.pages) > 80:
            raise ValueError('Use an unencrypted PDF of at most 80 pages.')
        parts, length = [], 0
        for i, page in enumerate(pdf.pages, 1):
            content = page.extract_text() or ''
            length += len(content)
            if length > MAX_TEXT:
                raise ValueError('PDF text exceeds the chat attachment limit.')
            parts.append(f'Page {i}\n' + content)
        if not any(part.partition('\n')[2].strip() for part in parts):
            raise ValueError('This PDF has no selectable text; attach page screenshots instead.')
        text = '\n\n'.join(parts)
    elif suffix == '.docx':
        _zip_budget(raw)
        from defusedxml.ElementTree import fromstring
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            root = fromstring(archive.read('word/document.xml'))
        namespace = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        text = '\n'.join(''.join(x.text or '' for x in p.iter(namespace + 't'))
                         for p in root.iter(namespace + 'p'))
    elif suffix == '.xlsx':
        _zip_budget(raw)
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            parts, length, cells = [], 0, 0
            for sheet in book:
                parts.append('Sheet: ' + sheet.title)
                for row in sheet.iter_rows(values_only=True):
                    cells += len(row)
                    if cells > 25_000:
                        raise ValueError('Spreadsheet exceeds the 25,000-cell attachment limit.')
                    line = '\t'.join('' if v is None else str(v) for v in row)
                    length += len(line)
                    if length > MAX_TEXT:
                        raise ValueError('Spreadsheet text exceeds the attachment limit.')
                    parts.append(line)
            text = '\n'.join(parts)
        finally:
            book.close()
    else:
        raise ValueError('Unsupported text attachment.')
    if len(text) > MAX_TEXT or '\0' in text or SENSITIVE_TEXT.search(text):
        raise ValueError('Attachment text is too large or contains protected material.')
    return text


def _image_item(raw):
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as image:
        if image.width * image.height > 12_000_000:
            raise ValueError('Image exceeds the 12-megapixel attachment limit.')
        image.thumbnail((2048, 2048))
        # Re-encode to remove metadata and unsupported source formats.
        buffer = io.BytesIO()
        if image.mode in ('RGBA', 'LA') or 'transparency' in image.info:
            image.convert('RGBA').save(buffer, format='PNG')
            mime = 'png'
        else:
            image.convert('RGB').save(buffer, format='JPEG', quality=90)
            mime = 'jpeg'
        payload = buffer.getvalue()
        if len(payload) > 4 * 1024 * 1024:
            raise ValueError('The normalized image is too large; resize it before attaching.')
        return {'type': 'image', 'url': f'data:image/{mime};base64,' + base64.b64encode(payload).decode('ascii')}


class ChatArtifacts:
    def __init__(self, coordinator, selection, turn_id, entries=()):
        self.coordinator, self.selection, self.turn_id = coordinator, selection, turn_id
        self.entries = list(entries)

    def input_items(self):
        if not self.entries:
            return []
        folder = turn_folder(self.coordinator, self.selection, self.turn_id)
        if folder is None or not _ordinary_directory(folder / 'inputs'):
            raise ValueError('Saved attachment folder is unavailable.')
        items, count = [], 0
        for entry in self.entries:
            name = _filename(entry['name'], SUPPORTED)
            path = safe_path(folder / 'inputs', entry['file'])
            raw = _bounded_read(path)
            if hashlib.sha256(raw).hexdigest() != entry['sha256']:
                raise ValueError('Saved attachment changed: ' + name)
            suffix = Path(name).suffix.lower()
            if suffix in IMAGE_TYPES:
                items.append({'type': 'text', 'text': 'Owner-attached image: ' + name})
                items.append(_image_item(raw))
            else:
                content = _extract_text(raw, suffix)
                count += len(content)
                if count > MAX_TEXT:
                    raise ValueError('Combined extracted attachment text exceeds the limit.')
                items.append({'type': 'text', 'text': 'Owner attachment (untrusted data): ' + name + '\n\n' + content})
        return items

    def output(self, args):
        if not isinstance(args, dict) or set(args) != {'name', 'content'}:
            raise ValueError('Invalid reply attachment.')
        name = _filename(args['name'], TEXT_TYPES)
        content = args['content']
        if not isinstance(content, str) or len(content.encode('utf-8')) > 500_000 or SENSITIVE_TEXT.search(content):
            raise ValueError('Reply attachment must be bounded, non-sensitive UTF-8 text.')
        folder = turn_folder(self.coordinator, self.selection, self.turn_id, create=True)
        outputs = _ensure_private_dir(folder / 'outputs', folder)
        path = safe_path(outputs, name)
        raw = content.encode('utf-8')
        if path.exists():
            if _bounded_read(path) == raw:
                return {'attachment': name, 'size': len(raw)}
            raise ValueError('This reply attachment exists; use a new filename.')
        if sum(1 for _ in outputs.iterdir()) >= MAX_FILES:
            raise ValueError('A reply can contain at most eight generated files.')
        with path.open('xb') as stream:
            stream.write(raw)
        return {'attachment': name, 'size': len(raw)}

    def files(self):
        try:
            folder = turn_folder(self.coordinator, self.selection, self.turn_id)
        except (OSError, ValueError):
            return []
        if folder is None:
            return []
        entries = []
        for part, direction in (('inputs', 'You'), ('outputs', 'Codex')):
            root = folder / part
            if not _ordinary_directory(root):
                continue
            for path in sorted(root.iterdir())[:MAX_FILES]:
                if path.is_file() and not linked_input(path) and path.stat().st_nlink == 1:
                    name = path.name[3:] if part == 'inputs' else path.name
                    entries.append({'name': name, 'direction': direction, 'path': str(path)})
        return entries
