"""Bounded direct attachment downloads for a single authorized account origin."""
from contextlib import contextmanager
import hashlib
from email.message import Message
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
import re
from socket import SHUT_RDWR
from tempfile import NamedTemporaryFile
from threading import Event, Thread
from time import monotonic
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from apps.codex_desktop_assistant.assistant.permissions import Denied, origin
from apps.codex_desktop_assistant.assistant.web_policy import network_intent

from .coordinator import _safe_path


MAX_BYTES = 32 * 1024 * 1024


def account_download_folder(directory):
    folder = directory / 'downloads'
    folder.mkdir(exist_ok=True)
    return _safe_path(directory, folder)


def download_link(url, allowed_origin):
    return (same_origin_url(url, allowed_origin) and network_intent('GET', url).kind == 'read')


def agent_read_link(url, label, allowed_origin):
    """Reject obvious state-changing links; arbitrary sites can still mutate on GET."""
    from apps.codex_desktop_assistant.assistant.action_policy import commit_label
    if not download_link(url, allowed_origin) or not isinstance(label, str) or commit_label(label).required:
        return False
    for segment in urlsplit(url).path.split('/'):
        words = re.sub(r'([a-z])([A-Z])', r'\1 \2', unquote(segment)).replace('_', ' ').replace('-', ' ')
        if commit_label(words).required or re.search(r'\b(?:logout|log out|signout|sign out)\b', words, re.I):
            return False
    return not re.search(r'\b(?:logout|log out|signout|sign out)\b', label, re.I)


def same_origin_url(url, allowed_origin):
    try:
        return (isinstance(url, str) and 0 < len(url) <= 4000
                and not any(ord(char) <= 32 or ord(char) >= 127 or char == '\\' for char in url)
                and origin(url) == allowed_origin)
    except (Denied, ValueError):
        return False


@contextmanager
def account_request(url, permissions, cookies, *, method='GET', headers=None, body=None, before_send=None):
    destination = origin(url)
    if (permissions.halted.is_set() or destination not in permissions.origins
            or not same_origin_url(url, destination)):
        raise Denied('The transfer is stopped or its address is outside the approved origin.')
    address = urlsplit(url)
    headers = {'Accept-Encoding': 'identity', **(headers or {})}
    pairs = [cookie['name'] + '=' + cookie['value'] for cookie in cookies
             if not cookie.get('partitionKey') and re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", cookie['name'])
             and re.fullmatch(r'[\x21\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]*', cookie['value'])]
    if pairs:
        headers['Cookie'] = '; '.join(pairs)
    connect = HTTPSConnection if address.scheme == 'https' else HTTPConnection
    target = address.path or '/'
    if address.query:
        target += '?' + address.query
    deadline = monotonic() + 25
    connection = connect(address.hostname, address.port, timeout=5)
    finished = Event()

    def interrupt_stalled_transfer(sock):
        while not finished.wait(.15):
            if permissions.halted.is_set() or monotonic() >= deadline:
                try:
                    sock.shutdown(SHUT_RDWR)
                except OSError:
                    pass
                return

    try:
        connection.connect()
        if permissions.halted.is_set() or monotonic() >= deadline:
            raise Denied('The attachment transfer stopped before the request.')
        Thread(target=interrupt_stalled_transfer, args=(connection.sock,), daemon=True,
               name='account-transfer-stop').start()
        if before_send:
            before_send()
        if permissions.halted.is_set() or monotonic() >= deadline:
            raise Denied('The attachment transfer stopped before the request.')
        connection.request(method, target, headers=headers, body=body)
        with connection.getresponse() as response:
            yield response, deadline
    finally:
        finished.set()
        connection.close()


def save_attachment(url, directory, permissions, cookies, *, worker_reference=False):
    if not download_link(url, origin(url)):
        raise Denied('The download address could not be approved.')
    partial = None
    try:
        with account_request(url, permissions, cookies) as (response, deadline):
            if response.status != 200:
                raise ValueError(f'The attachment endpoint returned HTTP {response.status}.')
            disposition = Message()
            disposition['Content-Disposition'] = response.getheader('Content-Disposition', '')
            if disposition.get_content_disposition() != 'attachment':
                raise ValueError('The server must identify the response as an attachment.')
            if response.getheader('Content-Encoding', 'identity').strip().lower() != 'identity':
                raise ValueError('The attachment server returned unsupported content encoding.')
            size = response.getheader('Content-Length')
            if size is not None and (not size.isdecimal() or len(size) > 12 or int(size) > MAX_BYTES):
                raise ValueError('The attachment exceeds the 32 MiB download limit or reported an invalid size.')
            name = disposition.get_filename() or 'attachment'
            name = re.sub(r'[^ a-zA-Z0-9_.-]', '_', name.replace('\\', '/').rsplit('/', 1)[-1])
            name = name[:100].strip(' .') or 'attachment'
            folder = account_download_folder(directory)
            received = 0
            digest = hashlib.sha256()
            with NamedTemporaryFile(dir=folder, prefix='.partial-', delete=False) as output:
                partial = Path(output.name)
                while True:
                    if permissions.halted.is_set() or monotonic() >= deadline:
                        raise ValueError('The attachment download stopped or timed out.')
                    chunk = response.read1(64 * 1024)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > MAX_BYTES:
                        raise ValueError('The attachment exceeds the 32 MiB download limit.')
                    output.write(chunk)
                    digest.update(chunk)
            if size is not None and received != int(size):
                raise ValueError('The attachment was incomplete.')
            if permissions.halted.is_set():
                raise ValueError('The attachment download was stopped.')
            saved = folder / (uuid4().hex + '-' + name)
            partial.rename(saved)
            result = {'download': name, 'bytes': received}
            if worker_reference:
                result.update(_saved_name=saved.name, _sha256=digest.hexdigest())
            return result
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)
