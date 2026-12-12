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


# Additional metadata-bearing forms are available only in the explicitly
# reviewed delivery route, never through a worker's upload proposal.
SCOPED_FORM = r"""e => {
    const f=e.form;
    const elements=f && Object.getOwnPropertyDescriptor(HTMLFormElement.prototype,'elements').get.call(f);
    if (!f || e.tagName!=='INPUT' || e.type!=='file' || e.multiple ||
        e.matches(':disabled') || e.files.length || elements.length>30 ||
        (f.getAttribute('method')||'get').toLowerCase()!=='post' ||
        (f.getAttribute('enctype')||'').toLowerCase()!=='multipart/form-data' ||
        f.getAttribute('target')) return null;
    const controls=Array.from(elements).filter(c=>!c.matches(':disabled'));
    if (controls.filter(c=>c.type==='file').length!==1) return null;
    const submits=controls.filter(c=>(c.tagName==='BUTTON'||c.tagName==='INPUT') && c.type==='submit');
    if (submits.length!==1 || controls.some(c=>c.type==='image')) return null;
    const submit=submits[0];
    if (['formaction','formmethod','formenctype','formtarget','formnovalidate'].some(x=>submit.hasAttribute(x))) return null;
    const sensitive=/password|secret|token|captcha|otp|credit.?card|card.?number|cc-|cvv|cvc|iban|mfa|two.factor|security.?code|verification.?code|one.?time|sign.?in|log.?in|username|payment|billing/i;
    for (const c of controls) {
        const label=(c.getAttribute('aria-label')||c.labels?.[0]?.innerText||c.placeholder||c.name||'');
        if (c.type==='password' || (c.type!=='hidden' && sensitive.test(label+' '+(c.autocomplete||'')))) return null;
        if (c!==e && c.willValidate && !c.validity.valid) return null;
    }
    const hidden=[], visible=[];
    let files=0;
    for (const [name,value] of new FormData(f,submit).entries()) {
        if (typeof value!=='string') {
            if (name!==e.name || value.size || value.name) return null;
            files++;
            continue;
        }
        const named=controls.filter(c=>c.name===name);
        if (!named.length || named.some(c=>c.type==='file') ||
            (named.some(c=>c.type==='hidden') && named.some(c=>c.type!=='hidden'))) return null;
        (named.every(c=>c.type==='hidden')?hidden:visible).push([name,value]);
    }
    if (files!==1) return null;
    return {url:new URL(f.getAttribute('action')||document.URL,document.baseURI).href,
            field:e.name,hidden,visible,labels:[(submit.getAttribute('aria-label')||submit.innerText||submit.value||'Submit').slice(0,200)],
            scoped:true};
}"""


def _scoped_target(form, site):
    if not isinstance(form, dict) or set(form) != {'url','field','hidden','visible','labels','scoped'}:
        return None
    if not same_origin_url(form['url'], site) or form['scoped'] is not True:
        return None
    address = urlsplit(form['url'])
    if (address.query or address.fragment or re.search(
            r'(?:^|[/_-])(log-?in|sign-?in|oauth|auth|authenticate|authorize|checkout|payment|purchase|subscribe|unsubscribe|unpublish|delete|refund|withdraw|transfer)(?:$|[/_.-])',
            address.path, re.I)):
        return None
    if request_review('POST', form['url']).category in {'payment', 'security', 'destructive'}:
        return None
    if (not isinstance(form['labels'], list) or len(form['labels']) != 1 or
            not isinstance(form['labels'][0], str) or
            commit_label(form['labels'][0]).category in {'payment','security','destructive'} or
            re.match(r'^\s*(?:unpublish|unsubscribe)\b', form['labels'][0], re.I)):
        return None
    if not isinstance(form['field'], str) or not FIELD.fullmatch(form['field']):
        return None
    hidden, visible = form['hidden'], form['visible']
    if not isinstance(hidden, list) or not isinstance(visible, list) or len(hidden)>10 or len(visible)>30:
        return None
    from .runner import SENSITIVE_TEXT
    for pairs, private in ((hidden, True), (visible, False)):
        for pair in pairs:
            if (not isinstance(pair, list) or len(pair)!=2 or
                    not all(isinstance(x, str) for x in pair)):
                return None
            name, value = pair
            if not FIELD.fullmatch(name) or name == form['field'] or '\0' in value:
                return None
            if private:
                if not CSRF.fullmatch(name) or not 0<len(value)<=4096 or '\r' in value or '\n' in value:
                    return None
            elif len(value)>20000 or CSRF.fullmatch(name) or SENSITIVE_TEXT.search(value):
                return None
    if sum(len(value.encode('utf-8')) for _, value in visible)>100000:
        return None
    return form


def upload_target(element, site, *, scoped=False):
    if scoped:
        return _scoped_target(element.evaluate(SCOPED_FORM), site)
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
        result = {'upload_review': self.ident, 'file': self.filename, 'bytes': len(self.contents),
                  'sha256': self.digest, 'destination': display_url(self.target['url']),
                  'field': self.target['field'], 'csrf': len(self.target['hidden'])}
        if self.target.get('scoped'):
            result.update(scoped=True, label=self.target['labels'][0],
                          fields=[dict(name=name, value=value) for name, value in self.target['visible']])
        return result

    def send(self, coordinator, account, permissions, cookies, *, authorize=None, retry_of=None):
        if retry_of is not None and authorize is None:
            raise Denied('A retry requires a fresh owner approval.')
        if self.target.get('scoped') and authorize is None:
            raise Denied('Publishing metadata and files require exact scoped owner approval.')
        url = self.target['url']
        address = urlsplit(url)
        boundary = 'portfolio-' + uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                 for name, value in [*self.target['hidden'], *self.target.get('visible', [])]]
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
