"""Session-only, read-only social account snapshots. No redirects or raw API logs."""
import http.client
import json
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

ENDPOINTS = {
    'youtube': ('www.googleapis.com', '/youtube/v3/channels?part=statistics&mine=true',
                ('subscriberCount', 'viewCount', 'videoCount')),
    'tiktok': ('open.tiktokapis.com', '/v2/user/info/?fields=follower_count,likes_count,video_count',
               ('follower_count', 'likes_count', 'video_count')),
}


def snapshot(kind, token):
    host, path, keys = ENDPOINTS[kind]
    connection = http.client.HTTPSConnection(host, timeout=12)
    try:
        connection.request('GET', path, headers={'Authorization': 'Bearer ' + token})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError('Account check failed. Review authorization.')
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError('Unexpected response size.')
        data = json.loads(raw)
        if kind == 'youtube':
            channel, = data['items']
            values = channel['statistics']
        else:
            values = data['data']['user']
        metrics = {key: int(values[key]) for key in keys if key in values
                   and re.fullmatch('[0-9]{1,20}', str(values[key]))}
        if not metrics:
            raise ValueError('No metrics returned.')
        return metrics
    finally:
        connection.close()


class SocialChecks:
    def __init__(self):
        self.tokens = {}
        self.pending = {}
        self.lock = Lock()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='social-check')

    def authorize(self, account, kind, token):
        if kind not in ENDPOINTS or not re.fullmatch('[!-~]{1,8192}', token):
            raise ValueError('Enter a valid access token.')
        with self.lock:
            self.tokens[account,kind] = token

    def forget(self, account=None):
        with self.lock:
            for key in list(self.tokens):
                if account is None or key[0] == account:
                    del self.tokens[key]
            for ident, (key, future) in list(self.pending.items()):
                if account is None or key[0] == account:
                    future.cancel()
                    del self.pending[ident]

    def start(self, run):
        key = run['account_id'], run['kind']
        with self.lock:
            token = self.tokens.get(key)
            if not token:
                raise ValueError('Authorize this session first.')
            self.pending[run['id']] = key, self.pool.submit(snapshot, key[1], token)

    def result(self, ident):
        with self.lock:
            if ident not in self.pending:
                raise InterruptedError()
            _, future = self.pending[ident]
            if future.done():
                del self.pending[ident]
                return future.result()
