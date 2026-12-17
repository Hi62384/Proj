"""Read visible rows from an explicitly connected notification page, without clicks."""
from hashlib import sha256
import re
from urllib.parse import urlsplit, unquote

from apps.codex_desktop_assistant.assistant.permissions import origin
from apps.codex_desktop_assistant.assistant.web_policy import safe_text
from .communications import _line, _now
from .runner import SENSITIVE_TEXT


class ProfileBusy(Exception):
    pass


class BrowserCapacity(Exception):
    pass


class CheckProblem(Exception):
    """Only fixed, safe messages may be shown to the owner."""


def validate_page(url):
    url = url.strip()
    parts = urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or not (parts.scheme == 'https' or
                    parts.scheme == 'http' and parts.hostname in ('localhost', '127.0.0.1', '::1'))
            or len(url) > 2000 or re.search(r'[\s\\?#\x00-\x1f]', url)
            or SENSITIVE_TEXT.search(unquote(url))
            or re.search(r'/(?:logout|signout|delete|unsubscribe|login|signin|oauth|auth|reset|token)(?:/|$)',
                         unquote(parts.path), re.I)):
        raise ValueError('Use a direct HTTPS notification page without credentials, query, fragment or action links.')
    origin(url)
    return url


# The optional owner selector is a querySelectorAll argument, never executable source.
_ROWS = r"""selector => {
    if (document.querySelector('input[type=password]')?.getClientRects().length) return 'login';
    const choices = selector ? [selector] : [
        '[data-notification-id],[data-message-id],[data-event-id]',
        '[data-testid="notification"],.notification-item,.notification,[role="feed"] article',
        'main article,main li,main [role="listitem"],main [role="row"],main tbody tr',
        '[role="main"] article,[role="main"] [role="listitem"],[role="main"] [role="row"]'
    ];
    for (const css of choices) {
        let nodes;
        try { nodes = document.querySelectorAll(css); } catch { return 'invalid'; }
        const items = [];
        for (const el of Array.from(nodes).slice(0,300)) {
            if (!el.getClientRects().length || el.closest('nav,form,[hidden],[aria-hidden=true],header,footer')
                || el.matches('input,textarea,[contenteditable=true]') || el.querySelector('input[type=password]')) continue;
            const text = (el.innerText || '').trim().slice(0,4000);
            if (!text) continue;
            const id = el.dataset.notificationId || el.dataset.messageId || el.dataset.eventId || '';
            const stamp = el.querySelector('time')?.dateTime || '';
            items.push([id.slice(0,300), text, stamp.slice(0,60)]);
            if (items.length >= 50) break;
        }
        if (items.length) return items;
    }
    return [];
}"""


def read_rows(browser, url, selector, stop):
    def cancelled():
        return stop.is_set() or browser.permissions.halted.is_set()

    def restrict(route):
        request = route.request
        if (cancelled() or request.method not in ('GET', 'HEAD', 'OPTIONS')
                or request.is_navigation_request() and
                (request.redirected_from or request.frame != browser.page.main_frame
                 or request.url.rstrip('/') != url.rstrip('/'))):
            route.abort('blockedbyclient')
        else:
            route.fallback()

    if cancelled():
        raise InterruptedError()
    browser.start()
    browser.context.route('**/*', restrict)
    response = browser.goto(url, 'Check connected notification page.', False)
    if not response or not response.ok:
        raise CheckProblem('Page unavailable. Check the URL and sign in again if required.')
    for attempt in range(15):
        if cancelled():
            raise InterruptedError()
        browser.page.wait_for_timeout(300)
        if browser.page.url.rstrip('/') != url.rstrip('/'):
            raise CheckProblem('Page changed. Connect the final notification page directly.')
        rows = browser.page.evaluate(_ROWS, selector)
        if rows == 'login':
            raise CheckProblem('Sign in through the franchise browser, then close it.')
        if rows == 'invalid':
            raise CheckProblem('Invalid notification row selector.')
        if rows:
            return rows
    raise CheckProblem('No visible rows. The list may be empty. Check sign-in and the row selector.')


def messages(url, label, rows):
    for ident, text, stamp in reversed(rows[:50]):
        body = safe_text(text).strip()[:4000]
        if not body or SENSITIVE_TEXT.search(body):
            continue
        stable = re.sub(r'\b(?:just now|\d+\s*(?:s|m|h|d|seconds?|minutes?|hours?|days?)(?: ago)?)\s*$',
                        '', body, flags=re.I)
        event = ident or stamp + '\n' + _line(stable or body, 4000)
        key = sha256(('website\0' + url + '\0' + event).encode()).hexdigest()
        yield key, key, _line(body.splitlines()[0], 300), label + ' · ' + urlsplit(url).hostname, _now(), body
