"""Bounded binary and text deliverables in an exact, owner-scoped task folder."""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
from uuid import uuid4
from portfolio_autopilot.codex_relay.config import safe_path

NAME = 'portfolio_task_file'
CHUNK = 64 * 1024
FILE_LIMIT = 32 * 1024 * 1024
TOTAL_LIMIT = 128 * 1024 * 1024
TEXT = {'.md', '.txt', '.json', '.csv', '.py', '.js', '.mjs', '.cjs', '.ts', '.html', '.css', '.xml', '.svg',
        '.gd', '.cs', '.yaml', '.yml', '.toml', '.sql', '.ini', '.cfg', '.sh',
        '.mts', '.cts', '.tsx', '.jsx', '.go', '.rs', '.java', '.c', '.h', '.cpp', '.hpp', '.rb', '.php'}
BLOCKED = {'.exe', '.dll', '.com', '.msi', '.bat', '.cmd', '.scr', '.lnk', '.ps1', '.key', '.pem',
           '.pfx', '.p12', '.env', '.sqlite', '.db'}
TOOL = {"type": "function", "name": NAME,
        "description": "Read or write chunks of exact approved task files, including binary assets. "
                       "Use info for current SHA-256, read sequential offsets with that digest, "
                       "or write sequential base64 chunks to staging. Commit only on final=true. "
                       "No execution, publication, or permission changes.",
        "inputSchema": {"type": "object", "properties": {
            "operation": {"type": "string", "enum": ["info", "read", "write"]},
            "path": {"type": "string"}, "sha256": {"type": "string"},
            "offset": {"type": "integer"}, "data": {"type": "string"}, "final": {"type": "boolean"}},
            "required": ["operation", "path", "sha256", "offset", "data", "final"],
            "additionalProperties": False}}


def output_path(root, name):
    if (not isinstance(name, str) or '\\' in name or not name.startswith('deliverables/')
            or not PurePosixPath(name).suffix or PurePosixPath(name).suffix.lower() in BLOCKED
            or any(part.startswith('.') for part in PurePosixPath(name).parts)):
        raise ValueError('Choose a legitimate file under deliverables/, not an executable or secret file.')
    return safe_path(root, name)


def digest(path):
    if not path.is_file() or path.stat().st_size > FILE_LIMIT or path.stat().st_size == 0:
        raise ValueError('Missing, empty, or oversized deliverable.')
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inspect_file(path):
    from .runner import _text
    sha = digest(path)
    suffix = path.suffix.lower()
    if suffix in TEXT:
        value = _text(path.read_bytes())
        if not value.strip():
            raise ValueError('Blank text deliverable.')
        if suffix == '.json':
            json.loads(value)
        if suffix == '.py':
            compile(value, str(path), 'exec')
    else:
        signatures = {'.png': b'\x89PNG\r\n\x1a\n', '.jpg': b'\xff\xd8', '.jpeg': b'\xff\xd8',
                      '.pdf': b'%PDF-', '.zip': b'PK', '.docx': b'PK', '.xlsx': b'PK', '.pptx': b'PK'}
        if suffix in signatures:
            with path.open('rb') as f:
                if not f.read(len(signatures[suffix])).startswith(signatures[suffix]):
                    raise ValueError('Deliverable does not match its declared file format.')
    return sha


class TaskFiles:
    def __init__(self, root, paths, staging, active, *, readonly=False):
        self.root, self.paths, self.staging = Path(root), frozenset(paths), Path(staging)
        self.active, self.readonly = active, readonly
        self.pending, self.reads, self.reviewed = {}, {}, {}
        self.staging.mkdir(parents=True, exist_ok=True)

    def call(self, args):
        if not self.active():
            raise ValueError('Task stopped.')
        name, op, offset = args['path'], args['operation'], args['offset']
        if name not in self.paths or type(offset) is not int or offset < 0:
            raise ValueError('File is outside declared task scope or offset is invalid.')
        path = output_path(self.root, name)
        # A sequential read hashes the actual bytes delivered to the reviewer.
        # Avoid rehashing a large file for every 64 KiB chunk.
        existing = path.stat() if path.exists() else None
        size = existing.st_size if existing else 0
        stamp = (existing.st_size, existing.st_mtime_ns, existing.st_ctime_ns, existing.st_ino) if existing else None
        previous = self.reads.get(name) if op == 'read' else None
        if op == 'read' and offset and previous and previous[1] == offset and previous[3] == stamp:
            current = previous[0]
        elif op == 'write' and offset and name in self.pending and self.pending[name][3] == stamp:
            current = self.pending[name][1]
        else:
            current = digest(path) if existing else 'new'
        if op == 'info':
            return dict(exists=path.exists(), size=size, sha256=current)
        if args['sha256'] != current:
            raise ValueError('Deliverable changed; read its current hash first.')
        if op == 'read':
            if current == 'new' or offset > size:
                raise ValueError('File is missing or offset is invalid.')
            with path.open('rb') as f:
                f.seek(offset)
                raw = f.read(CHUNK)
            end = offset + len(raw)
            if offset == 0:
                self.reviewed.pop(name, None)
                previous = (current, 0, hashlib.sha256(), stamp)
            if previous and previous[0] == current and previous[1] == offset and previous[3] == stamp:
                hasher = previous[2]
                hasher.update(raw)
                self.reads[name] = (current, end, hasher, stamp)
                if end == size:
                    if hasher.hexdigest() != current or digest(path) != current:
                        self.reads.pop(name, None)
                        raise ValueError('Deliverable changed during independent reading.')
                    self.reviewed[name] = current
            return dict(data=base64.b64encode(raw).decode('ascii'), next_offset=end,
                        eof=end == size, sha256=current)
        if op != 'write' or self.readonly:
            raise ValueError('Independent task verification is read-only.')
        if not isinstance(args['data'], str) or len(args['data']) > CHUNK * 2:
            raise ValueError('Chunk too large.')
        raw = base64.b64decode(args['data'], validate=True)
        if len(raw) > CHUNK or offset + len(raw) > FILE_LIMIT:
            raise ValueError('File exceeds task size limit.')
        if offset == 0:
            if name in self.pending:
                self.pending.pop(name)[0].unlink(missing_ok=True)
            temporary = self.staging / (uuid4().hex + path.suffix)
            temporary.touch(exist_ok=False)
            self.pending[name] = (temporary, current, 0, stamp)
        if name not in self.pending:
            raise ValueError('Start writing at offset zero.')
        temporary, expected, written, original_stamp = self.pending[name]
        if expected != current or original_stamp != stamp or offset != written:
            raise ValueError('Write chunks in sequential order using the original hash.')
        with temporary.open('ab') as f:
            f.write(raw)
        end = offset + len(raw)
        self.pending[name] = (temporary, expected, end, original_stamp)
        if args['final']:
            combined = end + sum(output_path(self.root, p).stat().st_size for p in self.paths
                                 if p != name and output_path(self.root, p).is_file())
            if combined > TOTAL_LIMIT:
                raise ValueError('Combined task file size limit exceeded.')
            sha = inspect_file(temporary)
            if not self.active() or (digest(path) if path.exists() else 'new') != expected:
                raise ValueError('Task stopped or original changed before commit.')
            path.parent.mkdir(parents=True, exist_ok=True)
            output_path(self.root, name)
            os.replace(temporary, path)
            self.pending.pop(name)
            return dict(written=name, sha256=sha, size=end)
        return dict(next_offset=end)

    def close(self):
        for temporary, _, _, _ in self.pending.values():
            temporary.unlink(missing_ok=True)
        self.pending.clear()
