"""Bounded, explicitly owner-shared chat attachments.

Only normalized text and image data are passed to hosted Codex. Raw files,
local paths and attachment payloads never become project records or Git data.
"""
import base64
import binascii
import io
import json
from pathlib import Path
import zipfile

MAX_FILES = 6
MAX_FILE_BYTES = 8_000_000
MAX_TEXT_CHARS = 100_000
MAX_IMAGE_BYTES = 6_000_000
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.tif', '.tiff'}


def _name(name):
    from .runner import SENSITIVE_TEXT
    if (not isinstance(name, str) or not name or len(name) > 180 or
            any(ord(c) < 32 for c in name) or '/' in name or '\\' in name or
            name.lower().startswith('.env') or name.lower() in {'auth.json', 'credentials.json', 'id_rsa', 'id_ed25519'} or
            Path(name).suffix.lower() in {'.pem', '.key', '.pfx', '.p12', '.sqlite', '.sqlite3'} or
            SENSITIVE_TEXT.search(name)):
        raise ValueError('Choose a shareable file with an ordinary name, not a credential file.')
    return name


def checked_attachments(entries):
    from .runner import SENSITIVE_TEXT
    if not isinstance(entries, (list, tuple)) or len(entries) > MAX_FILES:
        raise ValueError(f'Attach up to {MAX_FILES} files per message.')
    result = []
    text_size = image_size = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('Invalid attachment.')
        name = _name(entry.get('name'))
        kind, data = entry.get('kind'), entry.get('data')
        if not isinstance(data, str) or not data:
            raise ValueError('An attachment is empty.')
        if kind == 'text':
            text_size += len(data)
            if text_size > MAX_TEXT_CHARS or '\0' in data:
                raise ValueError('Attachment text exceeds the 100,000-character limit or contains binary data.')
            if SENSITIVE_TEXT.search(data):
                raise ValueError('Remove credentials and protected download links from attachments before sending.')
            result.append(dict(name=name, kind=kind, data=data))
        elif kind == 'image':
            mime = entry.get('mime')
            if mime not in {'image/png', 'image/jpeg'} or len(data) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
                raise ValueError('Invalid or oversized image attachment.')
            try:
                raw = base64.b64decode(data, validate=True)
            except (binascii.Error, ValueError) as error:
                raise ValueError('Invalid image attachment.') from error
            image_size += len(raw)
            signature = b'\x89PNG\r\n\x1a\n' if mime == 'image/png' else b'\xff\xd8\xff'
            if not raw.startswith(signature) or image_size > MAX_IMAGE_BYTES:
                raise ValueError('Images must be PNG/JPEG and at most 6 MB combined.')
            result.append(dict(name=name, kind=kind, mime=mime, data=data))
        else:
            raise ValueError('Unsupported attachment type.')
    return result


def image_attachment(name, raw):
    """Decode, resize, and strip metadata from explicitly selected images."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    _name(name)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError('Images must be at most 8 MB before resizing.')
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.width * source.height > 24_000_000:
                raise ValueError('Image is too large; resize it before attaching.')
            source.thumbnail((2048, 2048))
            image = ImageOps.exif_transpose(source).convert('RGBA')
            background = Image.new('RGB', image.size, 'white')
            background.paste(image, mask=image.getchannel('A'))
            output = io.BytesIO()
            background.save(output, format='PNG', optimize=False)
            mime = 'image/png'
            if output.tell() > 2_000_000:
                output = io.BytesIO()
                background.save(output, format='JPEG', quality=88)
                mime = 'image/jpeg'
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError('Could not read the image.') from error
    return checked_attachments([dict(name=name, kind='image', mime=mime,
                                    data=base64.b64encode(output.getvalue()).decode('ascii'))])[0]


def _bounded_text(parts):
    result = []
    size = 0
    for part in parts:
        if not part:
            continue
        size += len(part) + 1
        if size > MAX_TEXT_CHARS:
            raise ValueError('File text exceeds 100,000 characters; attach a smaller excerpt.')
        result.append(part)
    return '\n'.join(result).strip()


def _office_guard(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        if len(package.infolist()) > 2000 or sum(info.file_size for info in package.infolist()) > 32_000_000:
            raise ValueError('Office document is too large after decompression.')


def _pdf_text(raw):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted or len(reader.pages) > 40:
        raise ValueError('Attach an unlocked PDF of up to 40 pages.')
    def parts():
        for i, page in enumerate(reader.pages):
            text = page.extract_text()
            if text and text.strip():
                yield f'Page {i + 1}\n{text}'
    return _bounded_text(parts())


def _docx_text(raw):
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    _office_guard(raw)
    document = Document(io.BytesIO(raw))
    def parts():
        for block in document.iter_inner_content():
            if isinstance(block, Paragraph):
                yield block.text
            elif isinstance(block, Table):
                for row in block.rows:
                    yield '\t'.join(cell.text for cell in row.cells)
    return _bounded_text(parts())


def _xlsx_text(raw):
    from openpyxl import load_workbook
    _office_guard(raw)
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
    def parts():
        cells = 0
        for sheet in book:
            yield 'Sheet: ' + sheet.title
            for row in sheet.iter_rows(values_only=True):
                cells += len(row)
                if cells > 20_000:
                    raise ValueError('Spreadsheet is too large; attach a smaller excerpt.')
                yield '\t'.join('' if value is None else str(value) for value in row)
    try:
        return _bounded_text(parts())
    finally:
        book.close()


def file_attachment(filename):
    path = Path(filename)
    name = _name(path.name)
    if not path.is_file() or path.is_symlink():
        raise ValueError('Select a regular file.')
    with path.open('rb') as source:
        raw = source.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError('Files must be at most 8 MB.')
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return image_attachment(name, raw)
    try:
        if suffix == '.pdf':
            data = _pdf_text(raw)
        elif suffix == '.docx':
            data = _docx_text(raw)
        elif suffix == '.xlsx':
            data = _xlsx_text(raw)
        else:
            data = raw.decode('utf-8-sig')
    except ValueError as error:
        if isinstance(error, UnicodeError):
            raise ValueError('Unsupported binary file. Use UTF-8 text, PDF, DOCX, XLSX or an image.') from error
        raise
    except Exception as error:
        raise ValueError('Could not extract text from this file.') from error
    if not data.strip():
        raise ValueError('No readable text found; attach a screenshot for scanned documents.')
    return checked_attachments([dict(name=name, kind='text', data=data)])[0]


def initialize_attachments(db):
    db.execute("""CREATE TABLE IF NOT EXISTS portfolio_chat_attachments (
        owner TEXT NOT NULL, turn_id TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY(owner, turn_id))""")


def prepare_attachments(coordinator, entries):
    result = checked_attachments(entries)
    if result and Path(coordinator.db_path).resolve().is_relative_to(Path(coordinator.repo).resolve()):
        raise ValueError('Attachments require private controller storage outside the repository.')
    return result


def store_attachments(db, owner, ident, entries):
    if entries:
        db.execute('INSERT INTO portfolio_chat_attachments VALUES (?,?,?)',
                   (owner, ident, json.dumps(entries, ensure_ascii=False)))


def load_attachments(db, owner, ident):
    row = db.execute('SELECT payload FROM portfolio_chat_attachments WHERE owner=? AND turn_id=?',
                     (owner, ident)).fetchone()
    return checked_attachments(json.loads(row['payload'])) if row else []


def attachment_context(entries):
    return [dict(name=entry['name'], kind=entry['kind'],
                 **({'text': entry['data']} if entry['kind'] == 'text' else {}))
            for entry in entries]


def image_inputs(entries):
    return tuple(dict(type='image', url='data:' + entry['mime'] + ';base64,' + entry['data'])
                 for entry in entries if entry['kind'] == 'image')


def attachment_label(names):
    return '\nAttached: ' + ', '.join(names) if names else ''
