"""Independent build acceptance: bind a separate review to executed, exact files.

The reviewer cannot edit the candidate, run external actions, or authorize new
scope. Its verdict is additional acceptance evidence, not a substitute for tests.
"""
import hashlib
import json
from pathlib import Path

from portfolio_autopilot.codex_relay.config import safe_path
from .development import DevelopmentError
from .runner import SENSITIVE_TEXT


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def review_candidate(workspace, evidence, claim, turn, cancelled):
    checkpoint = Path(evidence['path'])
    raw = checkpoint.read_bytes()
    if digest(raw) != evidence['sha256']:
        raise DevelopmentError('The tested candidate changed.')
    manifest = json.loads(raw)
    expected = {name: value for name, value in manifest['candidate'].items() if value != 'new'}
    seen = {}

    def read_only(args):
        if args.get('operation') not in {'read', 'list', 'check'}:
            raise ValueError('Independent acceptance is read-only.')
        result = workspace.call(args)
        if args.get('operation') == 'read' and result.get('exists'):
            seen[args['path']] = result['sha256']
        return result

    response = turn(expected, manifest, read_only)
    if cancelled.is_set():
        raise InterruptedError('Stopped during independent acceptance review.')
    if response.get('kind') != 'result' or any(seen.get(name) != value for name, value in expected.items()):
        raise DevelopmentError('Independent acceptance did not inspect every tested source and the approved project record.')
    try:
        verdict = json.loads(response['summary'])
        if (not isinstance(verdict, dict) or set(verdict) != {'verdict', 'report'}
                or verdict['verdict'] != 'GO' or not isinstance(verdict['report'], str)
                or not 1 <= len(verdict['report'].strip()) <= 6000
                or SENSITIVE_TEXT.search(verdict['report'])):
            raise ValueError('Incomplete acceptance')
    except (KeyError, TypeError, ValueError) as error:
        raise DevelopmentError('Independent acceptance did not confirm the full Phase 2 scope.') from error
    if workspace._manifest() != manifest['candidate']:
        raise DevelopmentError('The tested candidate changed during acceptance.')
    receipt = dict(project_id=claim['project_id'], record_sha256=claim['record_sha256'],
                   candidate_sha256=evidence['sha256'], files=expected, report=verdict['report'])
    content = json.dumps(receipt, ensure_ascii=False, sort_keys=True).encode('utf-8')
    with (checkpoint.parent / 'independent-review.json').open('xb') as stream:
        stream.write(content)
    return digest(content)


def validate_review_receipt(checkpoint, candidate_sha256, project_id, expected):
    try:
        checkpoint = Path(checkpoint)
        if checkpoint.name != 'verified-development.json' or checkpoint.is_symlink():
            raise ValueError('Invalid checkpoint')
        raw = checkpoint.read_bytes()
        if len(raw) > 8000000 or digest(raw) != candidate_sha256:
            raise ValueError('Candidate changed')
        manifest = json.loads(raw)
        receipt = safe_path(checkpoint.parent, 'independent-review.json')
        if receipt.stat().st_size > 1000000:
            raise ValueError('Review exceeds its size limit')
        raw = receipt.read_bytes()
        if digest(raw) != expected:
            raise ValueError('Independent review changed')
        review = json.loads(raw)
        if (review['project_id'] != project_id or review['candidate_sha256'] != candidate_sha256
                or review['record_sha256'] != manifest['original'].get('PROJECT.md')
                or review['files'] != {name: value for name, value in manifest['candidate'].items() if value != 'new'}
                or not isinstance(review['report'], str) or not review['report'].strip()):
            raise ValueError('Review does not match tested files')
        return review
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise ValueError('The independently verified build receipt is missing, stale, or invalid.') from error
