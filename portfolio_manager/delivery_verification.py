"""Verify actual public or explicitly shared account delivery; never submit a form.

Existing account browser upload and form approvals remain the only mutation
route. A public search or observed private account result is acceptance evidence,
not authority to spend, send, publish, or repeat an uncertain transaction.
"""
from datetime import datetime, timezone
import hashlib
import json
from urllib.parse import urlsplit, urlunsplit

from .public_execution import validate_targets, public_url


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def validate_delivery_target(value):
    if not isinstance(value, dict) or set(value) != {'mode', 'platform', 'host', 'criteria'}:
        raise ValueError('Delivery requires mode, platform, host and concrete acceptance criteria.')
    if value['mode'] not in {'public', 'account'}:
        raise ValueError('Choose public or owner-shared account delivery.')
    target = {k: value[k] for k in ('platform', 'host', 'criteria')}
    result = validate_targets(dict(release=[target], marketing=[target]))['release'][0]
    from .runner import SENSITIVE_TEXT
    if SENSITIVE_TEXT.search(json.dumps(result, ensure_ascii=False)):
        raise ValueError('Remove protected data from the delivery target.')
    return dict(result, mode=value['mode'])


def account_url(value, target):
    # The actual account page may have an opaque query. Never save/share it.
    parts = urlsplit(value)
    if (parts.scheme != 'https' or parts.username or parts.password
            or parts.port not in (None, 443) or not parts.hostname
            or not (parts.hostname == target['host'] or parts.hostname.endswith('.' + target['host']))):
        raise ValueError('Open the exact approved account platform in its shared browser.')
    return urlunsplit((parts.scheme, parts.netloc, parts.path or '/', '', ''))


def verify_delivery(*, identity, target, title, manifest, criteria, instructions,
                    turn, stop, inspect=None):
    """Only trusted host observations can support a successful delivery receipt."""
    from .runner import SENSITIVE_TEXT
    target = validate_delivery_target(target)
    if stop.is_set():
        raise InterruptedError('Stopped before delivery verification.')
    # Restrict what is disclosed: no attachments, account credentials, raw
    # project records or arbitrary local files go to hosted public research.
    context = dict(identity=identity, title=title, target=target, criteria=criteria,
                   deliverables=manifest)
    opened = set()
    observed = None
    if target['mode'] == 'account':
        if inspect is None:
            raise ValueError('Open the project or owning franchise browser at the actual delivery receipt and share that page.')
        page = inspect()
        if not isinstance(page, dict) or not page.get('observation') or not isinstance(page.get('text'), str):
            raise ValueError('The shared account page has no inspectable delivery evidence.')
        page_text = page['text'][:24000]
        if not page_text.strip() or SENSITIVE_TEXT.search(page_text):
            raise ValueError('The account page is empty or contains protected data; use a sanitized receipt view.')
        url = account_url(page['url'], target)
        observed = dict(url=url, title=str(page.get('title', ''))[:300], text=page_text)
        context['observed_page'] = observed
    else:
        # Only explicit safe URLs from owner instructions are useful as leads.
        import re
        links = []
        for raw in re.findall(r'https://[^\s<>"\)]+', instructions or ''):
            try:
                links.append(public_url(raw.rstrip('.,;'), target))
            except ValueError:
                pass
        context['owner_public_links'] = links[:8]

    def emit(event, value):
        if event == 'RESEARCH_SOURCE_OPENED' and target['mode'] == 'public':
            try:
                opened.add(public_url(value, target))
            except (ValueError, TypeError):
                pass

    directive = ('Independently verify the actual completed delivery, not a draft, local artifact, '
                 'upload acknowledgement, generic platform page, or plan. Check identity, '
                 'all required deliverables and acceptance criteria. No external actions are allowed. '
                 'Return kind=result with summary JSON {"verdict":"GO","url":"exact observed result URL",'
                 '"report":"specific evidence and limitations"} only if the actual delivery is confirmed. '
                 'Otherwise return kind=owner with the exact missing action/evidence. '
                 + ('Inspect the supplied account observation only; do not infer a completed transaction.'
                    if observed else 'Find and directly open the actual result page on the approved public domain.'))
    if SENSITIVE_TEXT.search(json.dumps(context, ensure_ascii=False)):
        raise ValueError('The verification context contains protected data.')
    result = turn(directive + '\n\n' + json.dumps(context, ensure_ascii=False), emit, bool(observed))
    if stop.is_set():
        raise InterruptedError('Stopped during delivery verification.')
    if result.get('kind') != 'result':
        raise ValueError('Delivery is not verified: ' + str(result.get('summary', ''))[:500])
    try:
        review = json.loads(result['summary'])
        report = review['report']
        if (review['verdict'] != 'GO' or not isinstance(report, str) or not report.strip()
                or len(report) > 6000 or SENSITIVE_TEXT.search(report)):
            raise ValueError('Missing acceptance evidence.')
        url = review['url']
        if observed:
            if url != observed['url']:
                raise ValueError('The reviewed URL does not match the shared account page.')
            fresh = inspect()
            if account_url(fresh['url'], target) != observed['url'] or fresh['text'][:24000] != observed['text']:
                raise ValueError('The account observation changed during independent verification.')
        elif public_url(url, target) not in opened:
            raise ValueError('The runtime did not directly open the claimed public delivery.')
    except (TypeError, KeyError, ValueError) as error:
        raise ValueError('Delivery was not independently verified: ' + str(error)) from error
    return dict(identity=identity, target=target, manifest_sha256=digest(manifest), url=url,
                report=report.strip(), observation_sha256=digest(observed) if observed else digest(sorted(opened)),
                checked_at=datetime.now(timezone.utc).isoformat())


def check_receipt(receipt, identity, target, manifest):
    """Validate a host-generated receipt against current exact scope and bytes."""
    from .runner import SENSITIVE_TEXT
    target = validate_delivery_target(target)
    if (not isinstance(receipt, dict) or receipt.get('identity') != identity
            or receipt.get('target') != target or receipt.get('manifest_sha256') != digest(manifest)
            or not isinstance(receipt.get('report'), str) or not receipt['report'].strip()
            or len(receipt['report']) > 6000 or SENSITIVE_TEXT.search(receipt['report'])):
        raise ValueError('The delivery receipt does not match this verified task.')
    import re
    if not re.fullmatch(r'[0-9a-f]{64}', receipt.get('observation_sha256', '')):
        raise ValueError('The delivery receipt has no host observation.')
    datetime.fromisoformat(receipt['checked_at'])
    if target['mode'] == 'public':
        public_url(receipt['url'], target)
    elif account_url(receipt['url'], target) != receipt['url']:
        raise ValueError('Protected account URL details must not be retained.')
    return receipt


class DeliveryVerifier:
    def __init__(self, research, browsers, finances=None):
        self.research, self.browsers, self.finances = research, browsers, finances

    def verify(self, *, account, identity, target, title, manifest, criteria, instructions,
               model, effort, stop):
        inspected = None
        if target['mode'] == 'account':
            token = self.browsers.agent_share_token(account) if account else None
            if not token:
                raise ValueError('Open the project or owning franchise browser at the delivery result, enable sharing, then Resume Work.')
            def inspected():
                if stop.is_set() or self.browsers.agent_share_token(account) != token:
                    raise InterruptedError('Account page sharing stopped.')
                page = self.browsers.agent_command(account, token, 'inspect').result(timeout=35)
                if stop.is_set() or self.browsers.agent_share_token(account) != token:
                    raise InterruptedError('Account page sharing stopped.')
                return page
        usage = self.finances.usage_recorder(account.replace('-', ':', 1)) if self.finances and account and account.startswith('account-') else None
        def turn(prompt, observe, private):
            def emit(event, value):
                observe(event, value)
                if usage:
                    usage(event, value)
            return self.research._runtime_turn(prompt, stop, emit, lambda _: None, private_draft=private,
                                               model_choice=model, effort=effort)
        return verify_delivery(identity=identity, target=target, title=title, manifest=manifest, criteria=criteria,
                               instructions=instructions, turn=turn, stop=stop, inspect=inspected)
