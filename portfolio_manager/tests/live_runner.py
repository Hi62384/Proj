"""Opt-in disposable official runtime check. No project or account writes."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

from portfolio_autopilot.codex_relay.codex import Codex
from portfolio_autopilot.codex_relay.diagnostics import RelayError, sanitize
from portfolio_manager.runner import IsolatedWorkspace, OfficialExecutor
from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_runner import _record


def check_research(repo, private):
    host = ManagerHost(repo, private)
    stopped = threading.Event()
    deadline = threading.Timer(150, stopped.set)
    opened = []

    def capture(kind, value):
        if kind == 'RESEARCH_SOURCE_OPENED':
            opened.append(value)

    deadline.start()
    try:
        result = host.research._official_turn(
            uuid4().hex, '1a',
            'Disposable public-source check. Use hosted web search to directly open https://example.com/. '
            'Return only the verified page heading and examined URL in the result summary.',
            stopped, capture, lambda _: None)
        verified = (result.get('kind') == 'result' and 'example domain' in result.get('summary', '').lower()
                    and any(urlsplit(url).hostname == 'example.com' for url in opened))
        print(json.dumps({'research': 'passed' if verified else 'unverified', 'source_open_verified': verified}))
        return 0 if verified else 4
    except (RuntimeError, OSError, ValueError) as error:
        print(json.dumps({'research': 'blocked', 'error': sanitize(error),
                          'stage': getattr(error, 'stage', None), 'category': getattr(error, 'category', None),
                          'detail': getattr(error, 'detail', '')[:700]}))
        return 4
    finally:
        deadline.cancel()
        host.close()

def check_conversation(repo, private, selection):
    marker = 'SYNTHETIC-CONTINUITY-' + uuid4().hex[:12]

    def answer(host, ident, scope, prompt):
        host.conversations.send(ident, scope, prompt)
        deadline = time.monotonic() + 130
        while time.monotonic() < deadline:
            row = host.conversations.messages(ident, scope)[-1]
            if row['status'] == 'complete':
                return row
            if row['status'] in {'failed', 'interrupted'}:
                raise RuntimeError(row['detail'])
            time.sleep(.15)
        host.conversations.stop(ident, scope)
        raise TimeoutError('The conversation did not finish before its disposable test deadline.')

    try:
        host = ManagerHost(repo, private)
        try:
            scope = host.conversations.scope(selection)
            ident = host.conversations.create(selection, 'Research')
            first = answer(host, ident, scope, 'Remember this fictional continuity marker ' + marker +
                           '. Acknowledge the marker without calling tools.')
            first_usage = host.finances.report(selection)['measured_ai']
        finally:
            host.close()
        host = ManagerHost(repo, private)
        try:
            second = answer(host, ident, scope,
                            'Repeat exactly the fictional continuity marker from my prior message, without tools.')
            combined_usage = host.finances.report(selection)['measured_ai']
        finally:
            host.close()
        metered = (first_usage['turns'] == 1 and combined_usage['turns'] == 2
                   and all(0 < first_usage[key] < combined_usage[key] for key in ('input_tokens', 'output_tokens')))
        verified = bool(first['runtime_thread'] and first['runtime_thread'] == second['runtime_thread']
                        and marker in second['reply'] and metered)
        print(json.dumps({'conversation': 'passed' if verified else 'unverified',
                          'same_thread': first['runtime_thread'] == second['runtime_thread'],
                          'remembered_marker': marker in second['reply'], 'metering': metered}))
        return 0 if verified else 5
    except (RuntimeError, OSError, ValueError) as error:
        print(json.dumps({'conversation': 'blocked', 'error': sanitize(error)}))
        return 5


def check_private_draft(repo, private):
    marker = 'SYNTHETIC-PRIVATE-DRAFT-' + uuid4().hex[:12]
    host = ManagerHost(repo, private)
    try:
        account = host.income_accounts.create('N-demo', 'Synthetic account')
        project = uuid4().hex
        with host.coordinator._database(write=True) as db:
            db.execute('''INSERT INTO private_account_projects
                (id,account_id,thread_key,title,due_date,state,notes,source_version)
                VALUES (?,?,NULL,?,NULL,'working','','fixture')''', (project, account, 'Synthetic project'))
        host.private_drafts.start(project, 'Return exactly this one-line draft: ' + marker)
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            row = host.private_drafts.latest(project)
            if row['status'] == 'complete':
                file = host.private_projects.work_folder(project) / ('draft-' + row['id'] + '.md')
                verified = file.read_text(encoding='utf-8').strip() == marker
                print(json.dumps({'private_draft': 'passed' if verified else 'unverified',
                                  'private_file_verified': verified}))
                return 0 if verified else 6
            if row['status'] in {'failed', 'interrupted'}:
                raise RuntimeError(row['detail'])
            time.sleep(.2)
        host.private_drafts.stop(project)
        raise TimeoutError('The private draft did not finish before its disposable test deadline.')
    except (RuntimeError, OSError, ValueError) as error:
        print(json.dumps({'private_draft': 'blocked', 'error': sanitize(error)}))
        return 6
    finally:
        host.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inference', action='store_true', help='Run one synthetic ChatGPT turn after successful preflight.')
    parser.add_argument('--native', action='store_true', help='Check the native Windows backend instead of the provisioned Relay backend.')
    parser.add_argument('--research', action='store_true', help='Check one public source through the actual hosted research path.')
    parser.add_argument('--conversation', action='store_true', help='Verify a saved conversation across a controller restart.')
    parser.add_argument('--private-draft', action='store_true', help='Verify a synthetic private-project draft.')
    args = parser.parse_args()
    if args.private_draft and (args.inference or args.native or args.research or args.conversation):
        parser.error('--private-draft checks the private drafting path and is a separate mode.')
    if args.research and (args.inference or args.native):
        parser.error('--research checks the production research path and is a separate mode.')
    if args.conversation and (args.inference or args.native or args.research):
        parser.error('--conversation checks the production conversation path and is a separate mode.')
    with tempfile.TemporaryDirectory(prefix='portfolio-manager-runtime-check-') as temp:
        base = Path(temp)
        repo = base / 'repo'
        private = repo / 'business_portfolio' / '.local' / 'portfolio-manager'
        private.mkdir(parents=True)
        project = _record(repo, 'FAKE-001')
        if args.private_draft:
            return check_private_draft(repo, base / 'state')
        if args.research:
            return check_research(repo, base / 'state')
        if args.conversation:
            return check_conversation(repo, base / 'state', project.relative_to(repo).as_posix())
        expected = 'PORTFOLIO MANAGER FICTIONAL CHECK.'
        claim = {
            'project_id': 'FAKE-001', 'task_id': 'prepare',
            'record_path': project.relative_to(repo).as_posix(),
            'record_sha256': hashlib.sha256(project.read_bytes()).hexdigest(),
            'task': {'id': 'prepare', 'title': 'Fictional workspace smoke check',
                     'criteria': f'Write only this exact sentence in result.md: {expected}'},
        }
        stopped = threading.Event()
        staged = IsolatedWorkspace(repo, private, claim, stopped)
        executor = OfficialExecutor(runtime_base=base, prefer_wsl=not args.native)
        try:
            with executor.session(staged) as config:
                info = Codex(config).doctor()
            print(json.dumps({'preflight': 'passed', 'mode': info.get('mode'),
                              'profile': info.get('profile'), 'version': info.get('version'),
                              'authentication': info.get('authentication')}), flush=True)
        except RelayError as error:
            print(json.dumps({'preflight': 'blocked', 'category': error.category, 'stage': error.stage,
                              'explanation': error.explanation, 'detail': sanitize(error.detail), 'action': error.action}))
            return 2
        except (RuntimeError, ValueError, OSError) as error:
            print(json.dumps({'preflight': 'blocked', 'error': sanitize(error)}))
            return 2
        if args.inference:
            result = None
            events = []
            def capture_event(kind, detail):
                if kind in ('WORKSPACE_REQUEST', 'WORKSPACE_DENIED', 'POLICY_DENIED'):
                    events.append({'kind': kind, 'detail': sanitize(detail)[:300]})
            try:
                result = executor.run(claim, staged, stopped, capture_event, lambda _: None)
                if result.get('kind') != 'result':
                    print(json.dumps({'inference': 'blocked', 'response_kind': result.get('kind'),
                                      'summary': sanitize(result.get('summary', ''))[:500],
                                      'question': sanitize(result.get('question', ''))[:500], 'events': events}))
                    return 3
                evidence = staged.evidence('result.md')
                if (staged.root / 'result.md').read_text(encoding='utf-8').strip() != expected:
                    raise RuntimeError('The fictional artifact failed the exact expected-content check.')
                print(json.dumps({'inference': 'passed', 'verified_artifact': True, 'sha256': evidence['sha256']}))
            except (RuntimeError, ValueError, OSError) as error:
                failure = {'inference': 'blocked', 'error': sanitize(error)}
                if isinstance(result, dict):
                    failure['response_kind'] = result.get('kind')
                    failure['summary'] = sanitize(result.get('summary', ''))[:500]
                failure['events'] = events
                print(json.dumps(failure))
                return 3
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
