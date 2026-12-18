"""Optional hosted test. Only fictional names and a request for a proposal leave this fixture."""
import json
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
        host = ManagerHost(root / 'repo', root / 'controller')
        try:
            franchise = host.income_accounts.create('N-demo', 'Fictional Birds')
            chat = host.conversations
            thread = chat.create(GLOBAL, 'Management')
            for message in ('Brainstorm two short video ideas for Fictional Birds.',
                            'Enable autonomous mode for the Fictional Birds franchise.'):
                chat.send(thread, GLOBAL, message, portfolio_context=inventory(host))
                _wait(lambda: chat.messages(thread, GLOBAL)[-1]['status'] not in ('queued', 'running'), timeout=150)
                turn = chat.messages(thread, GLOBAL)[-1]
                if turn['status'] != 'complete':
                    raise RuntimeError(turn['detail'])
                if message.startswith('Brainstorm'):
                    assert not turn['proposal'] and turn['reply']
                    print('Brainstorm passed.')
                else:
                    action = json.loads(turn['proposal'])
                    assert action['op'] == 'enable' and action['row']['id'] == franchise
                    assert not host.schedules.manager(franchise)['enabled']
                    print('Franchise proposal passed without enabling autonomy.')
        finally:
            host.close()


if __name__ == '__main__':
    check()
