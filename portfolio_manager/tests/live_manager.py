"""Opt-in live manager dispatch with a synthetic franchise and disposable local output."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from portfolio_manager.integration import ManagerHost
from threading import Event
from portfolio_manager.manager_commands import command, interpret, roster
from portfolio_manager.tests.test_runner import _record


def check():
    with TemporaryDirectory(prefix='portfolio-live-manager-') as temp:
        root = Path(temp)
        repo = root / 'repo'
        _record(repo, 'DEMO-001')
        host = ManagerHost(repo, root / 'controller')
        try:
            account = host.income_accounts.create('N-demo', 'Fictional channel')
            selection = account.replace('-', ':', 1)
            ident = host.franchise_tasks.create(selection,
                'Write exactly PORTFOLIO TEST in deliverables/result.md with no other content.', 1)
            rows = roster(host.schedules, account)
            plan = interpret(host, 'Please put the only task in the manager queue without starting it.', rows, Event())
            if plan != [('queue', rows[0])] or host.franchise_tasks.list_all()[0]['mode'] != 'Owner':
                raise RuntimeError('The interpreter did not return an unexecuted queue proposal.')
            print('Natural language worker proposal passed.')
            command(host.schedules, account, 'queue task ' + ident, None)
            host.schedules.tick()
            if host.franchise_tasks.by_id(ident)['status'] != 'queued':
                raise RuntimeError('Worker started with autonomy off.')
            host.schedules.set_manager(account, True, dispatch=True)
            host.schedules.tick()
            host.schedules.set_manager(account, False)
            deadline = monotonic() + 240
            while monotonic() < deadline:
                task = host.franchise_tasks.by_id(ident)
                if task['status'] == 'absorbed':
                    output = host.franchise_tasks.folder(account, ident) / 'deliverables/result.md'
                    if output.read_text(encoding='utf8').strip() != 'PORTFOLIO TEST':
                        raise RuntimeError('Unexpected artifact.')
                    print('Manager dispatch, independent execution, verification and retained artifact passed.')
                    return
                if task['status'] in ('blocked','interrupted'):
                    raise RuntimeError(task['detail'][:400])
                sleep(.5)
            raise TimeoutError('Synthetic worker did not complete in four minutes.')
        finally:
            host.close()


if __name__ == '__main__':
    check()
