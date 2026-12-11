"""Owner-reviewed, bounded, one-attempt standard form submission."""
from dataclasses import dataclass
from hashlib import sha256
import re
import sqlite3
from time import monotonic
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from apps.codex_desktop_assistant.assistant.browser import display_url
from apps.codex_desktop_assistant.assistant.permissions import Denied
from .browser_downloads import account_request, same_origin_url
from .browser_uploads import CSRF, FIELD


FORM = r'''e => {
 const f=e.form, type=(e.type||'').toLowerCase();
 const elements=f && Object.getOwnPropertyDescriptor(HTMLFormElement.prototype,'elements').get.call(f);
 if (!f || !((e.tagName==='BUTTON' && type==='submit') ||
             (e.tagName==='INPUT' && type==='submit')) || e.matches(':disabled') ||
     e.hasAttribute('formaction') || e.hasAttribute('formmethod') || e.hasAttribute('formenctype') ||
     (f.getAttribute('method')||'get').toLowerCase()!=='post' ||
     (f.getAttribute('enctype')||'application/x-www-form-urlencoded').toLowerCase()!=='application/x-www-form-urlencoded' ||
     f.getAttribute('target') || elements.length>30) return null;
 const url=new URL(f.getAttribute('action')||document.URL,document.baseURI).href;
 if (url.length>4000) return null;
 const sensitive=/password|captcha|otp|verification|credit.?card|card.?number|cc-|cvv|cvc|iban|mfa|two.factor|security.?code|one.?time|sign.?in|log.?in|username/i;
 for (const c of Array.from(elements)) {
   if (c.matches(':disabled')) continue;
   const label=(c.getAttribute('aria-label')||c.labels?.[0]?.innerText||c.placeholder||c.name||'');
   if (c.type==='password' || c.type==='file' || sensitive.test(label+' '+(c.autocomplete||''))) return null;
 }
 let pairs=[];
 for (const [name,value] of new FormData(f,e).entries()) {
   if (typeof value!=='string') return null;
   const controls=Array.from(elements).filter(c=>c.name===name && !c.matches(':disabled'));
   if (!controls.length) return null;
   if (controls.some(c=>c.type==='hidden') && controls.some(c=>c.type!=='hidden')) return null;
   const hidden=controls.length>0 && controls.every(c=>c.type==='hidden');
   pairs.push({name,value,hidden});
 }
 return {url, label:(e.getAttribute('aria-label')||e.innerText||e.value||'Submit').slice(0,200),pairs};
}'''


def form_target(element, site):
    target = element.evaluate(FORM)
    if not isinstance(target, dict) or not same_origin_url(target.get('url'), site):
        return None
    address = urlsplit(target['url'])
    pairs = target.get('pairs')
    if (address.query or address.fragment or re.search(r'(?:^|[/_-])(log-?in|sign-?in|oauth|auth|authenticate|authorize|checkout|payment|purchase|subscribe)(?:$|[/_.-])', address.path, re.I)
            or not isinstance(pairs, list) or not 1 <= len(pairs) <= 30):
        return None
    for pair in pairs:
        if (not isinstance(pair, dict) or set(pair) != {'name', 'value', 'hidden'} or
                not isinstance(pair['name'], str) or not FIELD.fullmatch(pair['name']) or
                not isinstance(pair['value'], str) or len(pair['value']) > 20000 or
                type(pair['hidden']) is not bool or (pair['hidden'] and not CSRF.fullmatch(pair['name']))):
            return None
    if len(urlencode([(p['name'], p['value']) for p in pairs]).encode('ascii')) > 100000:
        return None
    return target


def form_history(coordinator, account):
    with coordinator._database() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_form_attempts'").fetchone():
            return []
        return [dict(row) for row in db.execute('''SELECT endpoint,sha256,status,http_status,timestamp
            FROM account_form_attempts WHERE account=? ORDER BY timestamp DESC,rowid DESC LIMIT 30''', (account,))]


@dataclass(frozen=True)
class StagedForm:
    ident: str
    observation: str
    element: int
    target: dict
    until: float

    @classmethod
    def create(cls, observation, element, target):
        return cls(uuid4().hex, observation, element, target, monotonic() + 90)

    def review(self):
        return {'form_review': self.ident, 'destination': display_url(self.target['url']),
                'label': self.target['label'], 'fields': [
                    {'name': p['name'], 'value': '[verification field]' if p['hidden'] else p['value']}
                    for p in self.target['pairs']]}

    def send(self, coordinator, account, permissions, cookies, *, authorize=None):
        url = self.target['url']
        body = urlencode([(p['name'], p['value']) for p in self.target['pairs']]).encode('ascii')
        raw_digest = sha256(body).hexdigest()
        # Verification tokens can rotate between attempts. They are excluded
        # from the replay identity so unchanged owner-visible content is not
        # silently sent twice after an uncertain outcome.
        visible = urlencode([(p['name'], p['value']) for p in self.target['pairs'] if not p['hidden']]).encode('ascii')
        digest, endpoint = sha256(visible).hexdigest(), display_url(url)
        address = urlsplit(url)
        started = False

        def reserve():
            nonlocal started
            if authorize:
                authorize()
            with coordinator._database(write=True) as db:
                db.execute('''CREATE TABLE IF NOT EXISTS account_form_attempts (
                    account TEXT NOT NULL, endpoint TEXT NOT NULL, sha256 TEXT NOT NULL,
                    status TEXT NOT NULL, http_status INTEGER, timestamp TEXT NOT NULL,
                    PRIMARY KEY(account,endpoint,sha256))''')
                # Prior versions stored a hash of the complete request body.
                # It can still identify an exact replay with the same token.
                if db.execute('''SELECT 1 FROM account_form_attempts WHERE account=? AND endpoint=?
                                 AND sha256 IN (?,?)''', (account, endpoint, digest, raw_digest)).fetchone():
                    raise Denied('This form content was already attempted. Check the site before taking further action.')
                cursor = db.execute('''INSERT OR IGNORE INTO account_form_attempts
                    VALUES (?,?,?,'pending',NULL,CURRENT_TIMESTAMP)''', (account, endpoint, digest))
                if not cursor.rowcount:
                    raise Denied('This form content was already attempted. Check the site before taking further action.')
            started = True

        def outcome(status, code):
            with coordinator._database(write=True) as db:
                db.execute('''UPDATE account_form_attempts SET status=?,http_status=?
                    WHERE account=? AND endpoint=? AND sha256=?''', (status, code, account, endpoint, digest))

        try:
            with account_request(url, permissions, cookies, method='POST', body=body, before_send=reserve,
                                 headers={'Content-Type': 'application/x-www-form-urlencoded',
                                          'Origin': f'{address.scheme}://{address.netloc}'}) as (response, _):
                code = response.status
        except Exception:
            if not started:
                raise
            try:
                outcome('uncertain', None)
            except sqlite3.Error:
                pass
            raise ValueError('The form outcome is uncertain. Check the website before taking further action.') from None
        try:
            outcome('acknowledged' if 200 <= code < 300 else 'uncertain', code)
        except sqlite3.Error:
            raise ValueError(f'The site returned HTTP {code}. The pending attempt remains recorded for review.') from None
        if not 200 <= code < 300:
            raise ValueError(f'The form returned HTTP {code}. Check the website before taking further action.')
        return {'form_acknowledged': True, 'http_status': code}
