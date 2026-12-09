"""Authenticated app-server model discovery. No inference and no guessed models."""
from .config import validate_model_settings

EFFORTS = ('minimal', 'low', 'medium', 'high', 'xhigh')


def read_catalog(rpc):
    models, cursor, seen = {}, None, set()
    for _ in range(20):
        params = {'limit': 100}
        if cursor:
            params['cursor'] = cursor
        page = rpc.request('model/list', params)
        if not isinstance(page, dict) or not isinstance(page.get('data'), list):
            raise ValueError('Codex returned an invalid model catalog.')
        for row in page['data']:
            if not isinstance(row, dict) or row.get('hidden'):
                continue
            ident = row.get('model') or row.get('id')
            try:
                validate_model_settings(ident, '')
            except ValueError:
                continue
            if not ident:
                continue
            efforts = []
            for effort in row.get('supportedReasoningEfforts') or []:
                value = effort.get('reasoningEffort') if isinstance(effort, dict) else effort
                if value in EFFORTS and value not in efforts:
                    efforts.append(value)
            label = row.get('displayName') or row.get('display_name') or ident
            if not isinstance(label, str) or len(label) > 160 or any(ord(c) < 32 for c in label):
                label = ident
            models[ident] = dict(id=ident, label=label, efforts=efforts,
                                 default_effort=row.get('defaultReasoningEffort') or '',
                                 default=bool(row.get('isDefault')))
        cursor = page.get('nextCursor')
        if not cursor:
            return list(models.values())
        if not isinstance(cursor, str) or cursor in seen or len(cursor) > 2048:
            raise ValueError('Codex returned an invalid model catalog cursor.')
        seen.add(cursor)
    raise ValueError('Codex model catalog exceeded the pagination limit.')
