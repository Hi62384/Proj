"""Narrow workspace tabs keep review and private-work actions on screen."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication, QPushButton
    from portfolio_manager.workspace_window import WorkspaceWindow
except ModuleNotFoundError:
    QApplication = None

from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_runner import _record


@unittest.skipUnless(QApplication, 'PySide6 is required')
class NarrowWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_messages_and_private_project_fit_without_horizontal_scrolling(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'DEMO-001')
            with record.open('a', encoding='utf-8') as handle:
                handle.write('\n## Project brief\nA useful fixture with a readable overview and grouped tasks.\n'
                             '\n## Build and verification\n- [ ] Prepare the implementation and acceptance criteria.\n'
                             '  Keep this complete continuation visible at narrow window sizes.\n'
                             '- [x] Confirm the original scope.\n'
                             '- [ ] ' + 'Long recorded checklist description with explicit requirements. ' * 6 + '\n')
            host = ManagerHost(repo, root / 'state')
            window = None
            try:
                account = host.income_accounts.create('N-demo', 'Science Shorts')
                with host.coordinator._database(write=True) as db:
                    private = host.private_projects._insert(db, account, None, 'Prepare customer draft',
                                                            '2030-01-01', 'owner-created')
                    db.execute('INSERT INTO income_messages VALUES (?,?,?,?,?,?,?,?,?)',
                               (account, 'message', 'thread', 'Collaboration proposal: educational video series',
                                'studio@example.invalid', '2026-12-03', 'Fictional request for a creative outline.',
                                '2026-12-03', 0))
                window = WorkspaceWindow(host, host.workspace('a' * 32, {}),
                    on_emergency=lambda: None, on_stop_all=lambda: None, on_access=lambda: None,
                    on_close=lambda _: None, on_resume=lambda: None)
                window._sync.stop()
                window._entry_future.result(timeout=10)
                window.sync()
                window._sync_account_tree()
                window.show()
                from portfolio_manager.theme import NAVY, GOLD, TEXT, SURFACE
                self.assertEqual(window.palette().color(QPalette.ColorRole.Window), QColor(NAVY))
                self.assertEqual(window.tree.palette().color(QPalette.ColorRole.Base), QColor(SURFACE))
                self.assertEqual(window.tree.palette().color(QPalette.ColorRole.Text), QColor(TEXT))
                self.assertEqual(window.palette().color(QPalette.ColorRole.Link), QColor(GOLD))
                self.assertEqual(window.creation_panel.send.property('pmRole'), 'primary')
                self.assertEqual(window.conversation_panel.send.property('pmRole'), 'primary')
                # Exercise the whole franchise workspace plus niche/public/private
                # project views using the actual themed Qt widgets.
                franchise = account.replace('-', ':', 1)
                project = host.project_path_for_id('DEMO-001')
                views = [(franchise, tab, f'franchise-{tab}') for tab in
                         ('progress', 'overview', 'create', 'research', 'chat', 'communications', 'browser', 'organize')]
                views += [(project, tab, 'public-project-' + tab) for tab in ('progress', 'overview', 'chat', 'create')]
                views += [
                          ('private-project:' + private, 'overview', 'private-project')]
                for selection, tab, label in views:
                    self.assertTrue(window.select(selection))
                    window._open_detail_tab(tab)
                    for width, height in ((1280, 800), (900, 650)):
                        window.resize(width, height)
                        for _ in range(3):
                            self.app.processEvents()
                        page = window._detail_pages[tab]
                        with self.subTest(view=label, width=width):
                            self.assertEqual((window.width(), window.height()), (width, height))
                            self.assertEqual(page.horizontalScrollBar().maximum(), 0)
                            if label == 'public-project-progress':
                                from PySide6.QtWidgets import QLabel, QProgressBar
                                self.assertEqual(window.project_progress.findChild(QProgressBar, 'inspectorProgress').value(), 25)
                                self.assertIsNotNone(window.project_progress.findChild(QLabel, 'inspectorNextAction'))
                                self.assertEqual(len(window.project_progress.findChildren(QLabel, 'inspectorTaskText')), 2)
                            if label == 'public-project-overview':
                                from PySide6.QtWidgets import QLabel
                                self.assertIn('readable overview', window.project_summary.findChild(QLabel, 'inspectorDescription').text())
                            for button in page.findChildren(QPushButton):
                                if button.isVisible():
                                    self.assertGreaterEqual(button.height(), 26, button.text())
                                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(),
                                                            button.text())
                            # Test the rendered colors rather than just CSS text.
                            image = window.grab().toImage()
                            colors = {image.pixelColor(x, y).name()
                                      for x in range(0, image.width(), 12)
                                      for y in range(0, image.height(), 12)}
                            self.assertIn(NAVY, colors)
                            self.assertIn(SURFACE, colors)
                            tabs = window.detail_tabs.tabBar().grab().toImage()
                            accent = {tabs.pixelColor(x, y).name()
                                      for x in range(tabs.width())
                                      for y in range(tabs.height())}
                            self.assertIn(GOLD, accent | colors)
                            destination = os.environ.get('PM_THEME_SCREENSHOTS')
                            if destination:
                                folder = Path(destination)
                                folder.mkdir(parents=True, exist_ok=True)
                                self.assertTrue(image.save(str(folder / f'navy-gold-{label}-{width}.png')))
                self.assertIn('Owner-created private project', window.private_project_panel.source.text())
            finally:
                if window is not None:
                    window.close()
                    window._pool.shutdown(wait=True, cancel_futures=True)
                    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                    self.app.processEvents()
                host.close()


if __name__ == '__main__':
    unittest.main()
