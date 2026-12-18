"""Optional hosted test. Only fictional names and a request for a proposal leave this fixture."""
import json
import subprocess
from unittest.mock import patch
from portfolio_manager.tracker_bridge import Session, HOME
from pathlib import Path
from tempfile import TemporaryDirectory

from portfolio_manager.conversations import GLOBAL
from portfolio_manager.integration import ManagerHost
from portfolio_manager.portfolio_chat import inventory
from portfolio_manager.tests.test_runner import _record, _wait


def check():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        _record(root / 'repo', 'DEMO-001')
        repo = root / 'repo'
        source = repo / 'portfolio_manager' / 'example.py'
        source.parent.mkdir()
        source.write_text("title = 'Birds'\n", encoding='utf8')
        subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
        subprocess.run(['git', 'add', 'portfolio_manager/example.py'], cwd=repo, check=True)
        host = ManagerHost(root / 'repo', root / 'controller')
        patcher = None
        try:
            franchise = host.income_accounts.create('N-demo', 'Fictional Birds')
            chat = host.conversations
            thread = chat.create(GLOBAL, 'Management')
            calls = []
            request = Session.request

            def record(session, args):
                result = request(session, args)
                if result.get('ok'):
                    calls.append(json.loads(args['request'])['op'])
                return result

            patcher = patch.object(Session, 'request', record)
            patcher.start()
            if (HOME / 'portfolio.py').exists():
                uid = host.research.library.save('.', '', 'Competitor', 'Bird Feed Weekly', 'Fictional baseline 714 widgets')
                host.research.library.share(uid, True)
                chat.send(thread, GLOBAL, 'Use tracker_devtools research_search for Bird Feed Weekly and tell me the fictional widget count.',
                          portfolio_context=inventory(host))
                _wait(lambda: chat.messages(thread, GLOBAL)[-1]['status'] not in ('queued', 'running'), timeout=150)
                turn = chat.messages(thread, GLOBAL)[-1]
                assert turn['status'] == 'complete', turn['detail']
                assert '714' in turn['reply'] and 'research_search' in turn['reply'], 'Missing DevTools research retrieval'
                print('Retrieved the shared observation via Task Tracker DevTools.')
            for message in ('Brainstorm two short video ideas for Fictional Birds.',
                            'Enable autonomous mode for the Fictional Birds franchise.',
                            'Edit Portfolio Manager source portfolio_manager/example.py to set title to Green Birds.'):
                chat.send(thread, GLOBAL, message, portfolio_context=inventory(host))
                _wait(lambda: chat.messages(thread, GLOBAL)[-1]['status'] not in ('queued', 'running'), timeout=150)
                turn = chat.messages(thread, GLOBAL)[-1]
                if turn['status'] != 'complete':
                    raise RuntimeError(turn['detail'])
                if message.startswith('Brainstorm'):
                    assert not turn['proposal'] and turn['reply']
                    print('Brainstorm passed.')
                elif message.startswith('Enable'):
                    action = json.loads(turn['proposal'])
                    assert action['op'] == 'enable' and action['row']['id'] == franchise
                    assert not host.schedules.manager(franchise)['enabled']
                    print('Franchise proposal passed without enabling autonomy.')
                else:
                    action = json.loads(turn['proposal'])
                    assert action['op'] == 'program'
                    assert 'Green Birds' in action['changes']['portfolio_manager/example.py']['content']
                    assert 'Green Birds' not in source.read_text()
                    if (HOME / 'portfolio.py').exists():
                        assert 'patch' in calls, calls
                        print('Task Tracker operations:', calls)
                    print('Staged a scoped edit without changing source.')
        finally:
            if patcher:
                patcher.stop()
            host.close()


if __name__ == '__main__':
    check()
