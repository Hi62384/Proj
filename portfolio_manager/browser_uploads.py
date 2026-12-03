"""Owner-reviewed attachment payloads and a durable one-attempt dispatch record."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from apps.codex_desktop_assistant.assistant.action_policy import commit_label, request_review
from apps.codex_desktop_assistant.assistant.browser import display_url
from apps.codex_desktop_assistant.assistant.permissions import Denied

from .browser_downloads import account_request, same_origin_url
from .coordinator import _safe_path


MAX_UPLOAD_BYTES = 16 * 1024 * 1024
FIELD = re.compile(r'[a-zA-Z0-9_.\[\]-]{1,100}')
CSRF = re.compile(r'(?:csrf(?:_?token|middlewaretoken)?|_csrf|_token|authenticity_token|__RequestVerificationToken)', re.I)
FORM = """e => {
    const f = e.form;
    if (!f || e.tagName !== 'INPUT' || e.type !== 'file' || e.matches(':disabled') || e.multiple ||
        f.method !== 'post' || f.enctype !== 'multipart/form-data' ||
        f.elements.length > 30 || f.action.length > 4000) return null;
    const hidden = [];
    const labels = [];
    for (const control of Array.from(f.elements)) {
        if (control === e || control.matches(':disabled')) continue;
        if (control.type === 'submit' && !control.name && !control.hasAttribute('formaction') &&
            !control.hasAttribute('formmethod') && !control.hasAttribute('formenctype')) {
            labels.push((control.getAttribute('aria-label') || control.innerText || control.value || '').slice(0, 200));
            continue;
        }
        if (control.tagName !== 'INPUT' || control.type !== 'hidden' || !control.name ||
            control.name.length > 100 || control.value.length > 4096) return null;
        hidden.push([control.name, control.value]);
    }
    return {url:f.action, field:e.name, hidden, labels};
}"""


def upload_target(element, site):
    form = element.evaluate(FORM)
    if not form or not same_origin_url(form['url'], site) or request_review('POST', form['url']).required:
        return None
    address = urlsplit(form['url'])
    if address.query or address.fragment or any(commit_label(label).required for label in form['labels']):
        return None
    if not FIELD.fullmatch(form['field']) or len(form['hidden']) > 10:
        return None
    if any(not CSRF.fullmatch(name) or not 0 < len(value) <= 4096 or '\r' in value or '\n' in value
           for name, value in form['hidden']):
        return None
    return form


def upload_history(coordinator, account):
    with coordinator._database() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='account_upload_attempts'").fetchone():
            return []
        columns = 'endpoint,field,sha256,filename,size,status,http_status,timestamp'
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='account_upload_retries'").fetchone():
            query = f"""SELECT {columns} FROM (
                SELECT {columns}, rowid AS sequence, 0 AS retry FROM account_upload_attempts WHERE account=?
                UNION ALL SELECT {columns}, rowid, 1 FROM account_upload_retries WHERE account=?)
                ORDER BY timestamp DESC,retry DESC,sequence DESC LIMIT 30"""
            return [dict(row) for row in db.execute(query, (account, account))]
        return [dict(row) for row in db.execute(f"""SELECT {columns} FROM account_upload_attempts
            WHERE account=? ORDER BY rowid DESC LIMIT 30""", (account,))]


@dataclass(frozen=True)
class StagedUpload:
    ident: str
    observation: str
    element: int
    target: dict
    filename: str
    contents: bytes
    digest: str
    until: float

    @classmethod
    def read(cls, observation, index, target, path):
        path = Path(path)
        if not path.is_absolute():
            raise ValueError('Choose a local file to attach.')
        checked = _safe_path(Path(path.anchor), path)
        if not checked.is_file():
            raise ValueError('Choose a regular file to attach.')
        with checked.open('rb') as stream:
            contents = stream.read(MAX_UPLOAD_BYTES + 1)
        if len(contents) > MAX_UPLOAD_BYTES:
            raise ValueError('Choose a file of up to 16 MiB.')
        filename = re.sub(r'[^ a-zA-Z0-9_.-]', '_', path.name)[:100].strip(' .') or 'attachment'
        return cls(uuid4().hex, observation, index, target, filename, contents,
                   sha256(contents).hexdigest(), monotonic() + 90)

    def review(self):
        return {'upload_review': self.ident, 'file': self.filename, 'bytes': len(self.contents),
                'sha256': self.digest, 'destination': display_url(self.target['url']),
                'field': self.target['field'], 'csrf': len(self.target['hidden'])}

    def send(self, coordinator, account, permissions, cookies, *, authorize=None, retry_of=None):
        if retry_of is not None and authorize is None:
            raise Denied('A retry requires a fresh owner approval.')
        url = self.target['url']
        address = urlsplit(url)
        boundary = 'portfolio-' + uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                 for name, value in self.target['hidden']]
        field = self.target['field']
        parts.extend((f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{self.filename}"\r\n'
                      'Content-Type: application/octet-stream\r\n\r\n'.encode(), self.contents,
                      f'\r\n--{boundary}--\r\n'.encode()))
        endpoint = display_url(url)
        started = False
        attempt = (account, endpoint, field, self.digest)

        def reserve():
            nonlocal started
            if authorize:
                authorize()
            with coordinator._database(write=True) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS account_upload_attempts (
                    account TEXT, endpoint TEXT, field TEXT, sha256 TEXT,
                    filename TEXT, size INTEGER, status TEXT, http_status INTEGER, timestamp TEXT,
                    PRIMARY KEY(account, endpoint, field, sha256)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS account_upload_retries (
                    account TEXT, endpoint TEXT, field TEXT, sha256 TEXT,
                    filename TEXT, size INTEGER, status TEXT, http_status INTEGER, timestamp TEXT,
                    prior_effect_id TEXT PRIMARY KEY REFERENCES effects(id)
                )""")
                if retry_of is None:
                    repeated = db.execute("""SELECT 1 FROM account_upload_retries
                        WHERE account=? AND endpoint=? AND field=? AND sha256=?""", attempt).fetchone()
                    if repeated:
                        raise Denied('This file already has an upload attempt at this destination.')
                    cursor = db.execute("""INSERT OR IGNORE INTO account_upload_attempts
                        VALUES (?,?,?,?,?,?,'pending',NULL,CURRENT_TIMESTAMP)""",
                                        (*attempt, self.filename, len(self.contents)))
                else:
                    cursor = db.execute("""INSERT OR IGNORE INTO account_upload_retries
                        VALUES (?,?,?,?,?,?,'pending',NULL,CURRENT_TIMESTAMP,?)""",
                                        (*attempt, self.filename, len(self.contents), retry_of))
                if not cursor.rowcount:
                    raise Denied('This file already has an upload attempt at this destination. Check the site before taking further action.')
            started = True

        def record_outcome(state, status):
            with coordinator._database(write=True) as db:
                if retry_of is None:
                    db.execute("""UPDATE account_upload_attempts SET status=?,http_status=?
                        WHERE account=? AND endpoint=? AND field=? AND sha256=?""", (state, status, *attempt))
                else:
                    db.execute("""UPDATE account_upload_retries SET status=?,http_status=?
                        WHERE prior_effect_id=?""", (state, status, retry_of))

        try:
            with account_request(url, permissions, cookies, method='POST', before_send=reserve,
                                 headers={'Content-Type': f'multipart/form-data; boundary={boundary}',
                                          'Origin': f'{address.scheme}://{address.netloc}'},
                                 body=b''.join(parts)) as (response, _):
                status = response.status
        except Exception:
            if not started:
                raise
            try:
                record_outcome('uncertain', None)
            except sqlite3.Error:
                # The reservation still prevents this exact upload from being replayed.
                pass
            raise ValueError('The upload outcome is uncertain. Check the account website before taking further action.') from None
        accepted = 200 <= status < 300
        try:
            record_outcome('acknowledged' if accepted else 'uncertain', status)
        except sqlite3.Error:
            raise ValueError(f'The site returned HTTP {status}. The controller retained the pending attempt for review.') from None
        if not accepted:
            raise ValueError(f'The upload returned HTTP {status}. Check the account website before taking further action.')
        return {'upload_acknowledged': self.filename, 'http_status': status}
