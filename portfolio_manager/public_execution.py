"""Evidence-backed public release and marketing milestones.

A result report is a lead, not completion evidence. Only a separate research
turn with a recorded direct page open can issue a public-target receipt.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
import ipaddress

PHASE_KEYS = {'working_phase_3': 'release', 'working_phase_4': 'marketing'}


def validate_targets(value):
    if not isinstance(value, dict) or set(value) != {'release', 'marketing'}:
        raise ValueError('Provide explicit release and marketing targets.')
    result = {}
    for phase, targets in value.items():
        if not isinstance(targets, list) or not 1 <= len(targets) <= 40:
            raise ValueError('Each public execution phase needs 1–40 approved targets.')
        checked = []
        for item in targets:
            if not isinstance(item, dict) or set(item) != {'platform', 'host', 'criteria'}:
                raise ValueError('Each target needs platform, host and concrete criteria.')
            name, host, criteria = (item[k] for k in ('platform', 'host', 'criteria'))
            if not isinstance(name, str) or not name.strip() or len(name) > 100:
                raise ValueError('Invalid target name.')
            if (not isinstance(host, str) or not re.fullmatch(
                    r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}', host)
                    or host.endswith(('.local', '.localhost', '.internal', '.test', '.invalid'))):
                raise ValueError('A public target needs an exact public DNS domain.')
            if not isinstance(criteria, str) or not criteria.strip() or len(criteria) > 2000:
                raise ValueError('A target needs concrete verification criteria.')
            if any(x['platform'].casefold() == name.strip().casefold() for x in checked):
                raise ValueError('Duplicate platform; combine its requirements into one target.')
            checked.append(dict(platform=name.strip(), host=host, criteria=criteria.strip()))
        result[phase] = checked
    return result


def public_url(value, target):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() for c in value):
        raise ValueError('A direct public result URL is required.')
    url = urlsplit(value)
    host = url.hostname or ''
    if (url.scheme != 'https' or url.username or url.password or url.port not in (None, 443)
            or not (host == target['host'] or host.endswith('.' + target['host']))
            or url.path in ('', '/') or url.query or url.fragment):
        raise ValueError('Use an exact HTTPS public result path on the approved platform, without a query or fragment.')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError('IP-address targets are not supported.')
    return url.geturl()


def verify_result(claim, response, turn, run_dir):
    from .runner import SENSITIVE_TEXT
    rule = claim['task']['verification']
    target = rule['target']
    if rule['record_sha256'] != claim['record_sha256']:
        raise ValueError('The approved target plan changed.')
    try:
        report = json.loads(response['summary'])
        url = public_url(report['url'], target)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError('No valid published result was provided; a draft is not completion.') from exc
    opened = set()

    def emit(event, value):
        if event == 'RESEARCH_SOURCE_OPENED':
            try:
                opened.add(public_url(value, target))
            except (ValueError, TypeError):
                pass

    prompt = json.dumps(dict(task='Independently inspect this exact public URL using hosted search. '
        'Open the exact URL, not a search snippet. Check the real public result belongs to the named project '
        'and satisfies every approved criterion. Drafts, account login pages, previews, generic platform '
        'pages and unrelated results are not completion. Do not make changes. Return kind=result with '
        'summary JSON {"verdict":"GO","url":exact_url,"report":factual explanation} only if all criteria '
        'are satisfied, otherwise report NO_GO.', project=claim['project_id'],
        project_title=claim.get('public_project_title', ''), phase=rule['phase'], target=target, url=url),
        ensure_ascii=False)
    verdict = turn(prompt, emit)
    try:
        checked = json.loads(verdict['summary'])
        explanation = checked['report']
        if (verdict['kind'] != 'result' or checked['verdict'] != 'GO' or checked['url'] != url
                or url not in opened or not isinstance(explanation, str)
                or not explanation.strip() or len(explanation) > 6000 or SENSITIVE_TEXT.search(explanation)):
            raise ValueError('The independent public acceptance checks did not pass.')
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('Public result was not independently verified; milestone remains unfinished.') from exc
    receipt = dict(project_id=claim['project_id'], task_id=claim['task_id'], phase=rule['phase'],
                   record_sha256=claim['record_sha256'], target=target, url=url, report=explanation,
                   checked_at=datetime.now(timezone.utc).isoformat())
    path = Path(run_dir) / 'verified-public-target.json'
    data = json.dumps(receipt, ensure_ascii=False, sort_keys=True).encode('utf-8')
    with path.open('xb') as f:
        f.write(data)
    return dict(kind='verified_public_target', path=str(path), sha256=hashlib.sha256(data).hexdigest())


def read_receipt(path, project_id, task):
    rule = task['verification']
    result = json.loads(Path(path).read_text(encoding='utf-8'))
    for field, expected in (('project_id', project_id), ('task_id', task['id']),
                            ('phase', rule['phase']), ('record_sha256', rule['record_sha256']),
                            ('target', rule['target'])):
        if result.get(field) != expected:
            raise ValueError('Public result receipt does not match the approved milestone.')
    public_url(result['url'], rule['target'])
    if not isinstance(result.get('report'), str) or not result['report'].strip():
        raise ValueError('Public result receipt is missing independent findings.')
    return result
