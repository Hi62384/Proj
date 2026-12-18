"""Windows-only, disposable two-process check of a standalone app update."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def child(root):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QLockFile, QTimer
    from portfolio_manager.program_reload import RESTORE
    from portfolio_manager.standalone import PortfolioDesktop

    app = QApplication(sys.argv)
    lock = QLockFile(str(root / 'application.lock'))
    assert lock.tryLock(100)
    restoring = RESTORE in os.environ
    from unittest.mock import patch
    with patch('portfolio_manager.model_catalog.ModelCatalog.refresh', return_value=False):
        desktop = PortfolioDesktop(app, root / 'repo', root / 'state', background=False)
    desktop.host.research.model_catalog.record({})
    window, = desktop.windows.values()
    if restoring:
        assert window.portfolio_chat.isVisible()
        assert window.portfolio_chat.panel.threads.currentData() == (root / 'thread').read_text()
        QTimer.singleShot(100, app.quit)
    else:
        window._open_portfolio_chat()
        (root / 'thread').write_text(window.portfolio_chat.panel.threads.currentData())
        desktop.host.reload_program()
        QTimer.singleShot(12000, app.quit)
    app.exec()
    lock.unlock()
    if restoring:
        (root / 'success').write_text(str(os.getpid()))
    else:
        assert desktop.program_reload.restore
        assert desktop.program_reload.launch().wait(timeout=25) == 0


def check():
    from portfolio_manager.tests.test_runner import _record
    with TemporaryDirectory() as temp:
        root = Path(temp)
        _record(root / 'repo', 'DEMO-090')
        (root / 'state').mkdir()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONPATH=str(Path(__file__).resolve().parents[2]),
                   LOCALAPPDATA=temp)
        proc = subprocess.Popen([sys.executable, __file__, temp], env=env)
        assert proc.wait(timeout=45) == 0
        deadline = monotonic() + 20
        while not (root / 'success').exists() and monotonic() < deadline:
            sleep(.1)
        assert int((root / 'success').read_text()) != proc.pid
        print('Restored the same portfolio chat in a new Windows process.')


if __name__ == '__main__':
    if len(sys.argv) > 1:
        child(Path(sys.argv[1]))
    else:
        check()
