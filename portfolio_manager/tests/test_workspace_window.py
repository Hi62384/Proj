"""The normal workspace view has only chat context and shared availability."""
from concurrent.futures import Future
import os
import json
from pathlib import Path
import sys
import threading
import time
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from portfolio_manager.integration import ManagerHost
from portfolio_manager.tests.test_runner import _record

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
Dashboard = None
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError:
    QApplication = None
    Qt = None
else:
    # The Bridge dashboard imports Windows-only desktop integrations. Headless
    # cross-platform tests can exercise the actual Portfolio Manager workspace
    # without loading those OS-specific modules.
    Dashboard = None
    if os.name == 'nt':
        bridge_path = Path(__file__).resolve().parents[2] / 'apps' / 'codex_desktop_assistant'
        with patch.object(sys, 'path', [str(bridge_path), *sys.path]):
            from bridge.dashboard import Dashboard
    from portfolio_manager.workspace_window import ROLE, NICHE_ID_ROLE, project_entries, search_paths, niche_entries, history_entries


@unittest.skipUnless(QApplication, 'PySide6 is required')
class WorkspaceWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_research_center(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-001')
            window = self._open_window(repo, root / 'state')
            try:
                window.research_button.click()
                view = window.research_center
                view.lib.save('.', '', 'Opportunity', 'Bird guide', 'Test hypothesis',
                              metrics=dict(revenue_cad=80,cost_cad=10,success_pct=50,owner_hours=2))
                view.menu.setCurrentRow(1)
                self.assertIn('15.00/h', view.items.item(0).text())
                view.recheck.click()
                self.assertIn('Bird guide', view.brief.toPlainText())
                for index in range(2,10):
                    view.menu.setCurrentRow(index)
                view.count.setValue(3)
                view.configure()
                self.assertEqual(view.lib.preferences()['recall'], 3)
                view.close()
                self.assertFalse(view.timer.isActive())
            finally:
                window._test_close()

    def test_program_edit_and_reload(self):
        from portfolio_manager.conversations import GLOBAL
        from portfolio_manager.tests.test_runner import _wait
        from portfolio_manager.portfolio_chat import shared, inventory
        from portfolio_manager.program_reload import busy_reason, ProgramReload
        from PySide6.QtCore import QObject
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-090')
            name = 'portfolio_manager/view.py'
            source = repo / name
            source.parent.mkdir()
            source.write_text('value = 1')
            window = self._open_window(repo, root / 'state')
            host = window.host
            desktop = QObject()
            desktop.host, desktop.windows = host, {window.workspace_id: window}
            reload = ProgramReload(desktop)
            reload.watch_edits(True)
            reload.loaded[source] = reload.signature(source)
            source.write_text('invalid = (')
            reload.scan()
            reload.scan()
            self.assertFalse(reload.timer.isActive())
            source.write_text('value = 1\n')
            reload.scan()
            reload.scan()
            self.assertTrue(reload.timer.isActive())
            reload.watch_edits(False)
            self.assertFalse(reload.timer.isActive())
            source.write_text('value = 1')
            def respond(conversation, thread, prompt, stop, emit, save_thread, **options):
                self.assertEqual(options['model_choice'], 'gpt-5')
                self.assertEqual(options['effort'], 'high')
                tool = options['program']
                sha = tool.call(dict(operation='read', path=name))['sha256']
                tool.call(dict(operation='replace', path=name, query='1', content='2', sha256=sha))
                save_thread('test')
                return dict(summary='Review the program change.')
            host.conversations.native_turn = respond
            host.conversations.resources = None
            catalog = host.research.model_catalog
            catalog.record({'gpt-5': ['high']})
            with patch('portfolio_manager.program_source.tracked', return_value={name}):
                try:
                    window._open_portfolio_chat()
                    dialog = window.portfolio_chat
                    panel = dialog.panel
                    panel.model.setCurrentIndex(panel.model.findData('gpt-5'))
                    panel.effort.setCurrentIndex(panel.effort.findData('high'))
                    panel.model.activated.emit(panel.model.currentIndex())
                    self.assertEqual(catalog.preference(GLOBAL), ('gpt-5', 'high'))
                    dialog.approved = shared(inventory(host))
                    panel.message.setPlainText('Edit value')
                    self.assertTrue(busy_reason(host, [window]))
                    panel.send.click()
                    thread = panel.threads.currentData()
                    _wait(lambda: host.conversations.messages(thread, GLOBAL)[0]['status'] == 'complete')
                    dialog.refresh()
                    with patch.object(dialog, '_approve', return_value=True):
                        dialog.action.click()
                    self.assertEqual(source.read_text(), 'value = 2')
                    self.assertTrue(reload.timer.isActive())
                    self.assertFalse(busy_reason(host, [window]))
                    with patch('portfolio_manager.program_reload.QApplication.quit') as quit_app:
                        reload.try_reload()
                        quit_app.assert_called_once()
                    self.assertEqual(reload.restore[0][2], thread)
                finally:
                    window._test_close()

    def test_portfolio_chat(self):
        from portfolio_manager.portfolio_chat import inventory, shared
        from portfolio_manager.conversations import GLOBAL
        from portfolio_manager.tests.test_runner import _wait
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-098')
            window = self._open_window(repo, root / 'state')
            try:
                service = window.host.conversations
                service.native_turn = service.resources = None
                window.host.research.model_catalog.record({})
                window.portfolio_chat_button.click()
                dialog = window.portfolio_chat
                panel = dialog.panel
                self.assertEqual(panel.scope, GLOBAL)
                rows = inventory(window.host)
                target = next(i for i, row in enumerate(rows) if row['kind'] == 'project')
                dialog.approved = shared(rows)
                proposal = dict(target=target, op='research_chat', text='Explore birds')
                service.turn = lambda *args: dict(summary='PORTFOLIO_ACTION ' + json.dumps(proposal))
                panel.message.setPlainText('Start a research chat')
                panel.send.click()
                thread = panel.threads.currentData()
                _wait(lambda: service.messages(thread, GLOBAL)[-1]['status'] == 'complete')
                dialog.refresh()
                self.assertTrue(dialog.action.isVisible())
                service.turn = lambda *args: dict(summary='Ideas')
                with patch.object(dialog, '_approve', return_value=False):
                    dialog.action.click()
                self.assertFalse(service.list('project:DEMO-098'))
                with patch.object(dialog, '_approve', return_value=True):
                    dialog.action.click()
                self.assertEqual(panel.scope, 'project:DEMO-098')
                self.assertIsNone(panel.project_work)
                research = panel.threads.currentData()
                _wait(lambda: not service.active)
                self.assertEqual(service.messages(research, panel.scope)[-1]['reply'], 'Ideas')
                dialog.back.click()
                self.assertEqual(panel.threads.currentData(), thread)
                self.assertFalse(dialog.action.isVisible())
            finally:
                window._test_close()

    def test_direct_create_and_manager_defaults(self):
        from portfolio_manager.project_management import create_niche
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-098')
            self._copy_templates(repo)
            child = create_niche(repo, 'business_portfolio/niches/demo', 'Birds')
            window = self._open_window(repo, root / 'state')
            try:
                self.assertTrue(window.select(child['path']))
                panel = window.creation_panel
                panel.tabs.setCurrentIndex(3)
                panel.message.setPlainText('Bird World\nProduce bird videos')
                panel.direct.click()
                account, = window.host.income_accounts.list(child['id'])
                self.assertFalse(window.manager_panel.enabled.isChecked())
                from portfolio_manager.inbox_dialog import InboxDialog
                with patch.object(InboxDialog,'exec',return_value=0) as show:
                    window.inbox_sources.click()
                    window.communications_panel.sources.click()
                    self.assertEqual(show.call_count,2)
                sources = window.host.schedules.sources
                dialog = InboxDialog(window, sources, account['id'])
                dialog.fields['label'].setText('Channel alerts')
                dialog.fields['url'].setText('https://example.org/notifications')
                with patch.object(window.host.account_browsers,'sign_in') as sign_in:
                    dialog.sign_in.click()
                    sign_in.assert_called_once_with(account['id'],'https://example.org/notifications')
                dialog.save.click()
                self.assertEqual(len(sources.list(account['id'])),1)
                dialog.buttons[1].click()
                self.assertFalse(sources.list(account['id'])[0]['enabled'])
                dialog.list.setCurrentIndex(0)
                dialog.kind.setCurrentIndex(1)
                for key, value in dict(label='Orders',host='imap.example.org',username='owner',
                                       password='fixture').items():
                    dialog.fields[key].setText(value)
                dialog.save.click()
                self.assertEqual(len(sources.list(account['id'])),2)
                self.assertFalse(dialog.fields['password'].text())
                dialog.deleteLater()
                self.assertIn('Produce bird videos',window.manager_panel.instructions.toPlainText())
                panel.message.setPlainText('Prioritize owl videos')
                with patch.object(window, '_share_creation_context', return_value={}), patch.object(
                        window.host.research, 'start_account') as start:
                    panel.next_decision.click()
                    self.assertEqual(start.call_args.kwargs['instructions'],'Prioritize owl videos')
                    self.assertEqual(start.call_args.kwargs['report_kind'],'franchise_tasks')
                    self.assertFalse(window.host.schedules.manager(account['id'])['enabled'])
                panel.tabs.setCurrentIndex(1)
                panel.message.setPlainText('Verify upload')
                panel.external.setChecked(True)
                panel.send.click()
                task, = window.host.franchise_tasks.list(account['id'])
                self.assertEqual(json.loads(task['plan'])['delivery'],'external')
                from PySide6.QtWidgets import QMessageBox
                panel.tabs.setCurrentIndex(0)
                self.assertFalse(panel.plan.isHidden())
                window.host.resources.memory_probe = lambda: (8192, 4096)  # Mock interpreter below.
                panel.message.setPlainText('Queue the upload task')
                ok = QMessageBox.StandardButton.Ok
                with patch.object(window.host.research,'private_draft_turn',
                                  return_value=dict(kind='result',summary='[["queue",0]]')), patch.object(
                        QMessageBox, 'exec', side_effect=[ok,QMessageBox.StandardButton.Cancel,ok,ok]):
                    panel.plan.click()
                    self.assertEqual(window.host.franchise_tasks.list_all()[0]['mode'],'Owner')
                    panel.plan.click()
                    self.assertEqual(window.host.franchise_tasks.list_all()[0]['mode'],'Manager',panel.status.text())
                panel.tabs.setCurrentIndex(2)
                panel.message.setPlainText('Owls\nDemonstrate silent flight')
                panel.direct.click()
                window._project_creation[1].result(timeout=10)
                window.sync()
                meta = window._current_project()[2]
                self.assertEqual((meta['account_id'],meta['title']),(account['id'],'Owls'))
            finally:
                window._test_close()

    def test_create_task_under_project(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            path = _record(repo, 'DEMO-095')
            window = self._open_window(repo, root / 'state')
            try:
                self.assertTrue(window.select(path.relative_to(repo).as_posix()))
                panel = window.creation_panel
                self.assertEqual([panel.tabs.tabText(i) for i in range(4)], ['Talk','Task','Project','Franchise'])
                panel.tabs.setCurrentIndex(1)
                panel.message.setPlainText('Draft a report')
                panel.send.click()
                window._sync_account_tree()
                self.assertEqual(len(window._task_rows), 1, panel.status.text())
                self.assertTrue(window.select('franchise-task:' + window._task_rows[0]['id']))
                self.assertEqual(window.tree.currentItem().parent().data(0, ROLE), path.relative_to(repo).as_posix())
            finally:
                window._test_close()

    def test_tree_working_checks_and_clicking_empty_space(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'DEMO-095')
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Franchise')
            window._sync_account_tree()
            self.assertTrue(window.select(record.relative_to(repo).as_posix()))
            project_item = window.tree.currentItem()
            project_item.setCheckState(0, Qt.CheckState.Checked)
            self.assertIn('DEMO-095', window.host.workspaces.working_projects())
            niche = project_item.parent()
            self.assertFalse(bool(niche.flags() & Qt.ItemFlag.ItemIsUserCheckable))
            account_item = next(niche.child(i) for i in range(niche.childCount())
                                if niche.child(i).data(0, ROLE) == account.replace('-', ':', 1))
            account_item.setCheckState(0, Qt.CheckState.Checked)
            self.assertIn(account, window.host.workspaces.working_projects())
            window.show()
            self.app.processEvents()
            QTest.mouseClick(window.tree.viewport(), Qt.MouseButton.LeftButton,
                             pos=QPoint(window.tree.viewport().width()-5, window.tree.viewport().height()-5))
            self.assertEqual(window.workspace_state['selection'], 'business_portfolio/niches')
            self.assertIsNone(window.tree.currentItem())
            self.assertTrue(window.detail_tabs.isHidden())
            self.assertTrue(window.record_header.isHidden())
            self.assertFalse(hasattr(window, 'mode'))
            window._test_close()

    def test_franchise_workspace_fits_laptop_and_keeps_selected_tab(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            project = _record(repo, 'DEMO-001').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Science channel',
                                                       purpose='Original science videos', platforms=['YouTube'])
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            window.show()
            for width, height in ((1280, 800), (900, 650)):
                window.resize(width, height)
                self.app.processEvents()
                self.assertLessEqual(window.minimumSizeHint().height(), height)
                self.assertFalse(hasattr(window, 'quick_actions'))
                for button in (window.open_record_folder, window.record_tools):
                    self.assertTrue(button.isVisible())
                    self.assertGreaterEqual(button.height(), 26)
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())
                self.assertIn('Original science videos', window.franchise_overview.toPlainText())
            window._open_detail_tab('create')
            self.assertEqual([window.detail_tabs.tabText(i) for i in range(window.detail_tabs.count())
                              if window.detail_tabs.isTabVisible(i)], ['Current Status', 'Overview', 'Work', 'Create', 'Inbox', 'Connections'])
            window.creation_panel.message.setPlainText('Research a channel idea')
            window.sync()
            self.assertIs(window.detail_tabs.currentWidget(), window._detail_pages['create'])
            self.assertTrue(window.select(project))
            self.assertIs(window.detail_tabs.currentWidget(), window._detail_pages['progress'])
            self.assertFalse(hasattr(window, 'quick_actions'))
            self.assertEqual([window.detail_tabs.tabText(i) for i in range(window.detail_tabs.count())
                              if window.detail_tabs.isTabVisible(i)], ['Progress', 'Overview', 'Work', 'Create'])
            self.assertEqual(window.creation_panel.message.toPlainText(), '')
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertEqual(window.creation_panel.message.toPlainText(), 'Research a channel idea')
            window._test_close()

    def test_research_my_idea_receives_reviewed_franchise_context(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'DEMO-001')
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Science channel',
                                                       purpose='Original science videos', platforms=['YouTube'])
            selection = account.replace('-', ':', 1)
            self.assertTrue(window.select(selection))
            reviewed = {'profile': {'title': 'Science channel', 'purpose': 'Original science videos',
                                    'status': 'planning', 'platforms': ['YouTube']}}
            with patch.object(window, '_ask_idea', return_value=('Explain black holes', True)), \
                    patch.object(window, '_review_management_evidence', return_value=reviewed) as review, \
                    patch.object(window.host.research, 'start_account') as start:
                window._start_integrated_research()
                start.assert_not_called()
                window._management_evidence_future[1].result(timeout=5)
                window._finish_management_evidence()
                self.assertEqual(review.call_args.args[0]['profile'], reviewed['profile'])
                start.assert_called_once()
                self.assertEqual(start.call_args.args[0], selection)
                self.assertEqual(start.call_args.kwargs['instructions'], 'Explain black holes')
                self.assertEqual(start.call_args.kwargs['reviewed_evidence'], reviewed)
            window._test_close()

    def test_franchise_overview_refreshes_status_and_newest_retained_outcomes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'DEMO-001')
            window = self._open_window(repo, root / 'state')
            accounts = window.host.income_accounts
            account = accounts.create('N-demo', 'Science channel')
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertIn('Planning', window.franchise_status.toPlainText())
            accounts.update_status(account, 'paused', expected='planning')
            window._sync_account_tree()
            self.assertIn('Paused', window.franchise_status.toPlainText())
            for day in range(1, 22):
                accounts.record_event(account, f'finished:{day}', 'project_completed',
                    dict(id=f'DEMO-{day:03d}', title=f'Episode {day:02d}', completed_at=f'2026-11-{day:02d}',
                         description='Saved outcome'))
            window._sync_account_tree()
            overview = window.franchise_status.toPlainText()
            self.assertLess(overview.index('Episode 21'), overview.index('Episode 20'))
            self.assertIn('Episode 07', overview)
            self.assertNotIn('Episode 06', overview)
            self.assertIn('Episode 01', window.account_history.toPlainText())
            # An unchanged refresh does not reset the reader's scroll position.
            with patch.object(window, '_show_income_account') as render:
                window._sync_account_tree()
                render.assert_not_called()
            window._test_close()

    def test_tree_progress_and_deadline_refresh_after_record_changes(self):
        from business_portfolio.tools.build_browser import parse_project
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            path = _record(repo, 'DEMO-001')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(path.relative_to(repo).as_posix()))
            item = window.tree.currentItem()
            meta, body = parse_project(path.read_text(encoding='utf-8'))
            meta.update(workflow_version=3, project_phase='working_phase_4', due_date='2030-07-01')
            path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            window._refresh_project_phase_rows()
            self.assertEqual(item.text(1), '75%')
            self.assertEqual(item.text(2), '2030-07-01')
            window._test_close()

    def test_finished_receipts_keep_niche_scope_filters_and_full_detail(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            parent = _record(repo, 'DEMO-001').relative_to(repo).as_posix()
            other = repo / 'business_portfolio/niches/other'
            other.mkdir()
            (other / 'NICHE.json').write_text(json.dumps({'id': 'N-other', 'path': 'other', 'title': 'Other',
                'parent': None, 'priority': 1, 'working': False}), encoding='utf-8')
            base = repo / 'business_portfolio/completed_projects'
            base.mkdir()
            for ident, niche, parent_id in (('DEMO-090', 'demo', None), ('DEMO-091', 'demo', 'DEMO-001'),
                                             ('OTHER-090', 'other', None)):
                receipt = dict(id=ident, title='Retained ' + ident, project_phase='complete',
                               completed_at='2026-11-01', niche_id='N-' + niche, niche_path=niche,
                               parent_id=parent_id, priority='P1', due_date='2030-01-01',
                               platform_tags=['YouTube'], description='Finished fixture',
                               completed_record='Full research and verified phase evidence ' + ident,
                               source_project=f'business_portfolio/niches/{niche}/{ident.lower()}/project.md',
                               artifact_directory=f'.local/completed/{ident}/work')
                (base / (ident + '.json')).write_text(json.dumps(receipt), encoding='utf-8')
            window = self._open_window(repo, root / 'state')
            window.visibility_filters['finite'].setChecked(False)
            window.visibility_filters['account'].setChecked(False)
            self.assertTrue(window.select('business_portfolio/niches/demo'))
            self.assertEqual(window._working_rows(set()), [])
            self.assertTrue(window.select(parent))
            self.assertEqual([row[1] for row in window._working_rows(set())], ['DEMO-001'])
            receipt_item = window.tree.currentItem()
            self.assertFalse(receipt_item.isHidden())  # parent of a matching completion
            self.assertTrue(window.select('business_portfolio/niches/other'))
            self.assertEqual(window._working_rows(set()), [])
            selection = 'business_portfolio/completed_projects/DEMO-090.json'
            self.assertTrue(window.select(selection))
            self.assertIn('Finished fixture', window.completed_detail.toPlainText())
            self.assertNotIn('Full research and verified phase evidence DEMO-090', window.completed_detail.toPlainText())
            self.assertIn('.local/completed/DEMO-090/work', window.completed_detail.toPlainText())
            item = window.tree.currentItem()
            self.assertEqual(item.text(1), '100%')
            self.assertEqual(item.parent().data(0, ROLE), 'business_portfolio/niches/demo')
            window._test_close()

    def test_retained_franchise_completion_keeps_only_matching_ancestors(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            unrelated = _record(repo, 'DEMO-099').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            accounts = window.host.income_accounts
            owner = accounts.create('N-demo', 'Fixture franchise')
            other = accounts.create('N-demo', 'Unrelated franchise')
            child = accounts.create('N-demo', 'Nested franchise', parent_id=owner)
            accounts.record_event(child, 'completed:DEMO-090', 'project_completed',
                                  dict(id='DEMO-090', title='Finished fixture', description='Retained description',
                                       project_phase='complete', completed_at='2026-11-01', account_id=child,
                                       parent_id=child, sale_links=['https://example.test/result']))
            window._sync_account_tree()
            selection = 'completed-project:' + child.removeprefix('account-') + ':DEMO-090'
            window.visibility_filters['finite'].setChecked(False)
            window.visibility_filters['account'].setChecked(False)
            self.assertTrue(window.select(selection))
            item = window.tree.currentItem()
            self.assertEqual(item.data(0, ROLE), selection)
            self.assertEqual(item.text(1), '100%')
            self.assertFalse(item.isHidden())
            self.assertEqual(item.parent().data(0, ROLE), child.replace('-', ':', 1))
            self.assertFalse(item.parent().isHidden())
            self.assertFalse(item.parent().parent().isHidden())
            items = window.tree.findItems('Unrelated franchise', Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive, 0)
            self.assertTrue(items and all(node.isHidden() for node in items))
            self.assertIn('Retained description', window.completed_detail.toPlainText())
            self.assertIn('https://example.test/result', window.completed_detail.toHtml())
            self.assertEqual(window._working_rows({'DEMO-090'}), [])
            with self.assertRaisesRegex(ValueError, 'local Portfolio Manager'):
                window.host.workspaces.select(window.workspace_id, selection, client='external')
            window._test_close()

    def test_worker_manager_uses_selected_project_and_displays_all_workers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            _record(repo, 'FAKE-002')
            window = self._open_window(repo, root / 'state')
            host = window.host
            first, second = host.coordinator.snapshot()['projects']
            self.assertTrue(window.select(first['record_path']))
            host.coordinator.register('demo', kind='background', project_id=second['id'])
            window.worker_manager_action.setChecked(True)
            panel = window.worker_manager_panel
            self.assertIs(window._workspace_pages.currentWidget(), panel)
            self.assertEqual(panel.context_record, first['record_path'])
            panel._apply_state(host.coordinator.snapshot(), {'eligible': 2})
            self.assertTrue(panel.start.isEnabled())
            self.assertEqual(panel.workers.topLevelItem(0).text(2), second['title'])

            # Exercise the real workspace/coordinator routing without starting Codex.
            with patch.object(host.supervisor, 'start') as launch:
                panel.start.click()
                assigned = window._worker_start.result(timeout=10)
                window.sync()
            launch.assert_called_once_with(assigned['id'])
            workers = {row['id']: row for row in host.coordinator.snapshot()['workers']}
            self.assertEqual(workers[assigned['id']]['target_project_id'], first['id'])
            panel._apply_state(host.coordinator.snapshot(), {'eligible': 2})
            self.assertEqual(panel.workers.topLevelItemCount(), 2)
            self.assertIn('Worker assigned', panel.notice.text())

            old_selection = host.get_workspace(window.workspace_id)
            self.assertTrue(window.select(second['record_path']))
            self.assertEqual(panel.context_record, second['record_path'])
            with self.assertRaisesRegex(ValueError, 'selection changed'):
                host.start_workspace_worker(window.workspace_id, expected_selection=old_selection['selection'],
                                            expected_revision=old_selection['revision'])
            window.worker_manager_action.setChecked(False)
            self.assertIs(window._workspace_pages.currentWidget(), window._explorer_page)
            self.assertEqual(host.get_workspace(window.workspace_id)['selection'], second['record_path'])

    def test_niche_can_create_local_planning_account(self):
        from PySide6.QtWidgets import QInputDialog
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-096')
            self._copy_templates(repo)
            from portfolio_manager.project_management import create_niche
            child = create_niche(repo, 'business_portfolio/niches/demo', 'Work')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(child['path']))
            with patch.object(QInputDialog, 'getText', return_value=('Science Channel', True)):
                window.new_account.click()
            self.assertEqual(window.account_choice.currentText(), 'Science Channel · planning')
            account, = window.host.income_accounts.list(child['id'])
            self.assertTrue(window.edit_account_status.isEnabled())
            with patch.object(QInputDialog, 'getItem', return_value=('Active', True)):
                window.edit_account_status.click()
            self.assertEqual(window.host.income_accounts.get(account['id'])['status'], 'active')
            self.assertIn('active', window.account_choice.currentText())
            self.assertIn('Status changed: Planning → Active', window.account_history.toPlainText())
            self._copy_templates(repo)
            window.creation_name.setText('First episode')
            window.creation_idea.setPlainText('Compare two original episode formats.')
            window.new_account_project.click()
            window._project_creation[1].result(timeout=10)
            window.sync()
            selected = window._current_project()
            self.assertEqual(selected[2]['account_id'], account['id'])
            self.assertEqual(selected[2]['title'], 'First episode')
            self.assertIn('Compare two original episode formats.', selected[1])
            window.creation_name.setText('Series production')
            window.new_child_franchise.click()
            subsidiary, = [row for row in window.host.income_accounts.list(child['id'])
                           if row['id'] != account['id']]
            self.assertEqual(subsidiary['parent_id'], selected[2]['id'])
            window._test_close()

    def test_account_history_displays_completed_record_and_legacy_entries(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-096')
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Fixture account')
            history = window.host.income_accounts
            other = history.create('N-demo', 'Other account')
            other_files = repo / 'business_portfolio/.local/account_completions/DEMO-002/original/work'
            other_files.mkdir(parents=True)
            history.record_event(other, 'completed:other', 'project_completed',
                                 {'id': 'DEMO-002', 'title': 'Other project', 'completed_at': '2026-01-01',
                                  'description': 'Other account'})
            history.record_event(account, 'completed:missing', 'project_completed',
                                 {'id': 'DEMO-003', 'title': 'Missing files', 'completed_at': '2026-01-01',
                                  'description': 'Missing'})
            retained = repo / 'business_portfolio/.local/account_completions/DEMO-001/original/work'
            retained.mkdir(parents=True)
            history.record_event(account, 'completed:new', 'project_completed',
                                 {'id': 'DEMO-001', 'title': 'New project', 'completed_at': '2026-01-01',
                                  'description': 'Delivered', 'completed_record': 'Evidence: verified fixture'})
            history.record_event(account, 'completed:old', 'project_completed',
                                 {'title': 'Old project', 'completed_at': '2025-01-01', 'description': 'Earlier'})
            self.assertTrue(window.select('business_portfolio/niches/demo'))
            window._show_income_account()
            text = window.account_history.toPlainText()
            self.assertIn('Evidence: verified fixture', text)
            self.assertIn(str(retained), text)
            self.assertIn('Old project', text)
            with patch('portfolio_manager.workspace_window.QInputDialog.getItem',
                       return_value=('DEMO-001 · New project', True)) as selector, \
                 patch('portfolio_manager.workspace_window.QDesktopServices.openUrl', return_value=True) as opened:
                window.open_completed_files.click()
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), retained)
            self.assertEqual(selector.call_args.args[3], ['DEMO-001 · New project'])
            window._test_close()

    def test_open_worker_drafts_is_limited_to_selected_project(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'DEMO-096')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(record.relative_to(repo).as_posix()))
            private = window.host.coordinator.db_path.parent / 'worker-runs'
            workspace = private / 'DEMO-096' / 'run-one' / 'workspace'
            workspace.mkdir(parents=True)
            (private / 'DEMO-097' / 'other' / 'workspace').mkdir(parents=True)
            with patch('portfolio_manager.workspace_window.QInputDialog.getItem',
                       return_value=('run-one · unverified draft', True)) as selector, \
                 patch('portfolio_manager.workspace_window.QDesktopServices.openUrl', return_value=True) as opened:
                window.open_worker_drafts.click()
            self.assertEqual(selector.call_args.args[3], ['run-one · unverified draft'])
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), workspace)
            (workspace.parent / 'verified-development.json').write_text('{}', encoding='utf-8')
            with patch('portfolio_manager.workspace_window.QInputDialog.getItem', return_value=('', False)) as selector:
                window.open_worker_drafts.click()
            self.assertEqual(selector.call_args.args[3], ['run-one · candidate checkpoint present; recheck required'])
            exports = workspace.parent / 'graphical-exports'
            exports.mkdir()
            (exports / 'fixture.png').write_bytes(b'fixture')
            with patch('portfolio_manager.workspace_window.QInputDialog.getItem',
                       return_value=('run-one · graphical exports; unverified', True)) as selector, \
                 patch('portfolio_manager.workspace_window.QDesktopServices.openUrl', return_value=True) as opened:
                window.open_worker_drafts.click()
            self.assertIn('run-one · graphical exports; unverified', selector.call_args.args[3])
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), exports)
            other = _record(repo, 'DEMO-097').relative_to(repo).as_posix()
            def change_selection(*args, **kwargs):
                window.select(other)
                return 'run-one · graphical exports; unverified', True
            with patch('portfolio_manager.workspace_window.QInputDialog.getItem', side_effect=change_selection), \
                 patch('portfolio_manager.workspace_window.QDesktopServices.openUrl') as opened:
                window.open_worker_drafts.click()
            opened.assert_not_called()
            window._test_close()

    def test_niche_discovery_accepts_blank_instructions_and_owner_limits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-098')
            window = self._open_window(repo, root / 'state')
            selection = 'business_portfolio/niches/demo'
            self.assertTrue(window.select(selection))
            self.assertFalse(window.discovery_settings.isHidden())
            self.assertEqual(window.start_research.text(), 'Research')
            window.discovery_budget.setText('45.50')
            window.discovery_days.setText('17')
            with patch.object(window, '_ask_idea', return_value=('', True)), patch.object(
                    window.host.research, 'start_discovery') as start:
                window.start_research.click()
            start.assert_called_once_with(selection, instructions='', budget='45.50', days=17)
            window._test_close()

    def test_conversation_panel_restores_separate_account_and_project_threads(self):
        from PySide6.QtWidgets import QInputDialog
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            project = _record(repo, 'DEMO-099').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Account').replace('-', ':', 1)
            panel = window.conversation_panel
            self.assertTrue(window.select(account))
            panel.toggle.setChecked(True)
            with patch.object(QInputDialog, 'getItem', return_value=('Management', True)):
                panel._create()
            account_chat = panel.threads.currentData()
            self.assertTrue(account_chat)
            self.assertTrue(window.select(project))
            self.assertEqual(panel.threads.count(), 0)
            with patch.object(QInputDialog, 'getItem', return_value=('Research', True)):
                panel._create()
            self.assertNotEqual(panel.threads.currentData(), account_chat)
            self.assertTrue(window.select(account))
            self.assertEqual(panel.threads.currentData(), account_chat)
            with patch.object(window.host.conversations, 'messages', return_value=[
                    {'message': 'Find sources', 'reply': '', 'status': 'running', 'progress': '',
                     'activity': 'Searching public sources', 'detail': 'Waiting'}]):
                panel.refresh()
                self.assertIn('Activity: Searching public sources', panel.transcript.toPlainText())
            window._test_close()

    def test_communication_excerpt_routes_to_selected_account_conversation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            project = _record(repo, 'DEMO-103').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            ident = window.host.income_accounts.create('N-demo', 'Inbox Account')
            account = ident.replace('-', ':', 1)
            self.assertTrue(window.select(account))
            self.assertFalse(window.communications_panel.isHidden())
            with patch.object(window.host.conversations, 'send') as send:
                window.communications_panel.analyze_excerpt.emit(ident, 'Approved excerpt')
                send.assert_called_once()
                thread, scope, prompt = send.call_args.args
                self.assertEqual(scope, 'account:' + ident)
                self.assertEqual(thread, window.conversation_panel.threads.currentData())
                self.assertIn('Approved excerpt', prompt)
                self.assertIn('untrusted communication data', prompt)
                send.reset_mock()
                window.conversation_panel.draft_contract_proposal('account-' + '0' * 32, 'Other account excerpt')
                send.assert_not_called()
                self.assertIn('Account selection changed', window.conversation_panel.status.text())
            self.assertTrue(window.select(project))
            self.assertTrue(window.communications_panel.isHidden())
            window._test_close()

    def test_financial_performance_saves_and_follows_selected_account(self):
        from PySide6.QtWidgets import QDialogButtonBox
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            window = self._open_window(repo, root / 'state')
            first = window.host.income_accounts.create('N-demo', 'Fixture account')
            second = window.host.income_accounts.create('N-demo', 'Other account')
            record_usage = window.host.finances.usage_recorder(first.replace('-', ':', 1))
            record_usage('CODEX_TOKEN_USAGE', ('fixture-thread', 'fixture-turn', 1_200, 75))
            self.assertTrue(window.select(first.replace('-', ':', 1)))
            window.finances_action.setChecked(True)
            panel = window.finances_panel

            def collect():
                try:
                    panel.pending[2].result(timeout=10)
                finally:
                    panel._poll()

            collect()
            self.assertIn('Fixture account', panel.title.text())
            self.assertIn('1,200 input tokens', panel.status.text())
            self.assertIn('CAD 150/month', panel.status.text())
            self.assertIn('Sustainability and expenses require separate review', panel.status.text())
            panel.add.click()
            dialog = panel.dialog[1]
            dialog.kind.setCurrentIndex(dialog.kind.findData('payment'))
            dialog.amount.setText('bad-amount')
            dialog.buttons.button(QDialogButtonBox.StandardButton.Save).click()
            with self.assertRaises(ValueError):
                collect()
            self.assertIs(panel.dialog[1], dialog)
            self.assertIn('Enter a number', dialog.error.text())
            dialog.amount.setText('43.75')
            dialog.buttons.button(QDialogButtonBox.StandardButton.Save).click()
            collect()
            collect()
            self.assertEqual(panel.rows.item(0, 2).text(), 'CAD 43.75')
            self.assertTrue(window.select(second.replace('-', ':', 1)))
            self.assertEqual(panel.rows.rowCount(), 0)
            collect()
            self.assertIn('Other account', panel.title.text())
            self.assertNotIn('Managed Codex', panel.status.text())
            self.assertEqual(panel.rows.rowCount(), 0)
            window.finances_action.setChecked(False)
            self.assertIs(window._workspace_pages.currentWidget(), window._explorer_page)
            window._test_close()

    def test_resource_dialog_applies_shared_limits(self):
        from portfolio_manager.resource_dialog import ResourceDialog
        from PySide6.QtWidgets import QLabel
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            window = self._open_window(repo, root / 'state')
            usage = window.host.finances.usage_recorder('.')
            usage('CODEX_TOKEN_USAGE', ('fixture-thread', 'fixture-turn', 10, 3))
            dialog = ResourceDialog(window, window.host.resources, window.host.account_browsers, window.host.finances)
            self.assertTrue(any('10 input tokens · 3 output tokens' in label.text()
                                for label in dialog.findChildren(QLabel)))
            dialog.inputs['ai_turns'].setValue(3)
            dialog.inputs['max_workers'].setValue(2)
            dialog.inputs['browser_sessions'].setValue(4)
            dialog.inputs['timeout_retries'].setValue(2)
            dialog.inputs['repair_retries'].setValue(3)
            dialog.inputs['graphical_sessions'].setValue(3)
            dialog.inputs['graphical_cpu_seconds'].setValue(60)
            dialog.inputs['graphical_address_mib'].setValue(1024)
            dialog.reduced.setChecked(True)
            dialog.save()
            state = window.host.resources.snapshot()
            self.assertEqual((state['ai_turns'], state['effective_ai_turns']), (3, 1))
            self.assertEqual((state['browser_sessions'], state['effective_browsers']), (4, 1))
            self.assertEqual(state['timeout_retries'], 2)
            self.assertEqual(state['repair_retries'], 3)
            self.assertEqual((state['graphical_sessions'], state['effective_graphical']), (3, 1))
            self.assertEqual((state['graphical_cpu_seconds'], state['graphical_address_mib']), (60, 1024))
            self.assertEqual(window.host.coordinator.control()['max_workers'], 2)
            window._test_close()

    def test_graphical_worker_is_scoped_to_the_selected_project(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QPixmap
        from portfolio_manager.graphical_dialog import GraphicalDialog
        from portfolio_manager.tests.test_graphical import project_fixture

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            document = project_fixture(repo, 'FAKE-001', 'Test document')
            window = self._open_window(repo, root / 'state')
            window._open_graphical_worker()
            self.assertIn('Select an active project', window.notice.text())
            record = document.parent.parent / 'project.md'
            self.assertTrue(window.select(record.relative_to(repo).as_posix()))
            window._open_graphical_worker()
            dialog = window.findChild(GraphicalDialog)
            self.assertIsNotNone(dialog)
            self.assertEqual(dialog.project, 'FAKE-001')
            self.assertEqual(dialog.work, document.parent)
            image = QPixmap(12, 9)
            image.fill(Qt.GlobalColor.red)
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            self.assertTrue(image.save(buffer, 'PNG'))
            frame = Future()
            with patch.object(window.host.graphical, 'active', return_value=True), patch.object(
                    window.host.graphical, 'busy', return_value=True), patch.object(
                    window.host.graphical, 'accepts_input', return_value=False), patch.object(
                    window.host.graphical, 'command', return_value=frame) as command:
                dialog.refresh()
                command.assert_called_once_with('FAKE-001', 'screenshot')
                self.assertFalse(dialog.type_text.isEnabled())
                frame.set_result(bytes(buffer.data()))
                dialog.refresh()
                self.assertFalse(dialog.preview.pixmap().isNull())
                dialog.refresh()
                command.assert_called_once()
                with patch.object(window.host.graphical, 'share_with_agent') as share:
                    self.assertFalse(dialog.agent_share.isChecked())
                    dialog.agent_share.setChecked(True)
                    share.assert_called_once_with('FAKE-001', True)
            with patch.object(window.host.graphical, 'active', return_value=False), patch.object(
                    window.host.graphical, 'busy', return_value=True), patch.object(
                    window.host.graphical, 'cleanup_error', return_value='Worker shutdown could not be confirmed.'):
                dialog.refresh()
                self.assertIn('shutdown could not be confirmed', dialog.status.text())
                self.assertFalse(dialog.stop.isEnabled())
                self.assertFalse(dialog.open.isEnabled())
            dialog.close()
            window._test_close()

    def test_account_schedule_dialog_is_opt_in_and_stays_scoped(self):
        from portfolio_manager.schedule_dialog import ScheduleDialog
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            project = _record(repo, 'FAKE-001').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Fixture account')
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertFalse(window.schedule_reviews.isHidden())
            dialog = ScheduleDialog(window, window.host.schedules, account)
            self.assertFalse(dialog.enabled.isChecked())
            dialog.hours.setValue(48)
            dialog.enabled.setChecked(True)
            dialog._save()
            self.assertIn('Next run', dialog.status.text())
            self.assertEqual(window.host.schedules.settings(account)[0]['performance']['hours'], 48)
            dialog.kind.setCurrentIndex(dialog.kind.findData('research'))
            self.assertFalse(dialog.enabled.isChecked())
            self.assertTrue(window.select(project))
            self.assertTrue(window.schedule_reviews.isHidden())
            dialog.deleteLater()
            window._test_close()

    def test_account_management_reviews_evidence_before_dispatch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-104')
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Fixture account')
            other = window.host.income_accounts.create('N-demo', 'Other account')
            self.assertTrue(window.select(account.replace('-', ':', 1)))

            def manage():
                window.manage_account_research.click()
                window._management_evidence_future[1].result(timeout=5)
                window._finish_management_evidence()

            with patch.object(window, '_review_management_evidence', return_value=None) as review, patch.object(
                    window.host.research, 'start_account') as start:
                manage()
                start.assert_not_called()
                self.assertIn('finances', review.call_args.args[0])
                review.return_value = {'history': {'completed_projects': 0}}
                manage()
                self.assertEqual(start.call_args.args[0], account.replace('-', ':', 1))
                self.assertEqual(start.call_args.kwargs['reviewed_evidence'], review.return_value)
                start.reset_mock()
                review.return_value = {}
                manage()
                self.assertNotIn('reviewed_evidence', start.call_args.kwargs)
                start.reset_mock()
                review.reset_mock()
                window.manage_account_research.click()
                pending = window._management_evidence_future[1]
                self.assertTrue(window.select(other.replace('-', ':', 1)))
                pending.result(timeout=5)
                window._finish_management_evidence()
                review.assert_not_called()
                start.assert_not_called()
            window._test_close()

    def test_job_applications_scoped_to_remote_search_and_research_saves_report_only(self):
        from portfolio_manager.applications_dialog import ApplicationsDialog
        from portfolio_manager.tests.test_applications import employment_fixture, move_fixture, verify_fixture

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = employment_fixture(repo)
            window = self._open_window(repo, root / 'state')
            host = window.host
            search = host.income_accounts.create(niche, 'Remote job search')
            selection = search.replace('-', ':', 1)
            window._entry_future.result(timeout=10)
            window.sync()
            self.assertTrue(window.select(selection))
            self.assertFalse(window.job_applications.isHidden())
            service = host.applications
            job = service.add(search, 'Fixture employer', 'Support engineer', 'https://jobs.example.invalid/open')
            verify_fixture(service, search, job)
            dialog = ApplicationsDialog(window, service, search)
            self.assertTrue(dialog.draft.isEnabled())
            self.assertEqual(dialog.entry['id'], job)
            with patch.object(host.conversations, 'send') as send:
                window.conversation_panel.draft_job_application(search, 'Support engineer\nApproved facts')
                window.conversation_panel.draft_job_application(search, 'Support engineer\nSecond approved facts')
                first, second = send.call_args_list
                self.assertNotEqual(first.args[0], second.args[0])
                self.assertIn('Use only qualifications', second.args[2])
                self.assertTrue(second.args[2].endswith('Second approved facts'))
            with patch.object(window, '_ask_idea', return_value=('Canada only', True)), patch.object(
                    host.research, 'start_account') as research:
                window._research_job_openings(selection, window._job_search_niche(search), dialog)
                self.assertEqual(research.call_args.args[0], selection)
                self.assertTrue(research.call_args.kwargs['review_only'])
                self.assertEqual(research.call_args.kwargs['report_kind'], 'job_openings')
                self.assertIn('Canadian eligibility', research.call_args.kwargs['instructions'])
                self.assertIn('Canada only', research.call_args.kwargs['instructions'])
            for stage in ('prepared', 'applied', 'accepted'):
                move_fixture(service, search, job, stage)
            row = service.get(search, job)
            accepted = service.create_employment(search, job, revision=row['revision'],
                                                 title='Employment account', purpose='Private conditions')
            self.assertTrue(window.select(accepted.replace('-', ':', 1)))
            self.assertTrue(window.job_applications.isHidden())
            dialog.deleteLater()
            window._test_close()

    def test_job_findings_import_shows_unverified_evidence(self):
        from portfolio_manager.applications_dialog import ApplicationsDialog
        from portfolio_manager.tests.test_applications import employment_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            niche = employment_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Search')
            dialog = ApplicationsDialog(window, window.host.applications, account, window.host.research)
            finding = {'employer': 'Employer', 'title': 'Role', 'direct_url': 'https://example.invalid/job',
                       'evidence': {'hours': 'Reported flexible hours'}}
            report = 'Findings\n```json\n' + json.dumps([finding]) + '\n```\n'
            with patch.object(window.host.research, 'latest_completed_report',
                              return_value={'report': report, 'status': 'complete'}):
                dialog._view_research()
                dialog._report_future.result(timeout=5)
                dialog._finish_research_load()
                self.assertIsNotNone(dialog._report_dialog)
            def fill(parent, title, fields, save, **kwargs):
                return True, save([report], False)
            with patch('portfolio_manager.applications_dialog.edit_record', side_effect=fill):
                dialog._import_findings()
                self.assertEqual(dialog.entry['stage'], 'discovered')
                self.assertIn('Unverified lead', dialog.preview.toPlainText())
                self.assertIn('Reported flexible hours', dialog.preview.toPlainText())
                dialog._import_findings()
                self.assertIn('existing openings were unchanged', dialog.status.text())
            dialog.reject()
            window._test_close()

    def test_contract_research_routes_posting_checks_to_selected_account(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            selection = account.replace('-', ':', 1)
            self.assertTrue(window.select(selection))
            def research(dialog):
                dialog.research_requested.emit()
                return 0
            with patch.object(ContractsDialog, 'exec', research), \
                 patch.object(window, '_research_account_report') as report:
                window._open_contracts()
            args = report.call_args.args
            self.assertEqual(args[0], selection)
            self.assertIn('application deadline', args[3])
            self.assertIn('location eligibility', args[3])
            self.assertIn('contact rules and consent', args[3])
            self.assertIn('recorded in the account opportunity tracker', args[3])
            self.assertEqual(report.call_args.kwargs['report_kind'], 'contract_opportunities')
            window._test_close()

    def test_account_research_selection_change_is_reported(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contracts')
            selection = account.replace('-', ':', 1)
            self.assertTrue(window.select(selection))
            dialog = ContractsDialog(window, window.host.contracts, account)
            def change_selection(**_):
                window.select('business_portfolio/niches/paid-work/freelancing-and-contracts')
                return 'Fixture focus', True
            with patch.object(window, '_ask_idea', side_effect=change_selection), \
                 patch.object(window.host.research, 'start_account') as start:
                window._research_account_report(selection, niche, dialog, 'Research')
            start.assert_not_called()
            self.assertIn('Account selection changed', dialog.status.text())
            dialog.reject()
            window._test_close()

    def test_contract_proposal_selection_change_is_reported_in_dialog(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            observed = []
            def change_selection(dialog):
                self.assertTrue(window.select('business_portfolio/niches/paid-work/freelancing-and-contracts'))
                dialog.proposal_requested.emit('Approved excerpt')
                observed.append(dialog.status.text())
                return 0
            with patch.object(ContractsDialog, 'exec', change_selection), \
                 patch.object(window.conversation_panel, 'draft_contract_proposal') as draft:
                window._open_contracts()
            draft.assert_not_called()
            self.assertIn('Account selection changed', observed[0])
            window._test_close()

    def test_contract_tracker_displays_selected_accounts_saved_research(self):
        from PySide6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QPushButton
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            dialog = ContractsDialog(window, window.host.contracts, account, window.host.research)
            dialog.show()
            with patch.object(window.host.research, 'latest_completed_report', return_value={'report': 'Saved fixture findings', 'status': 'complete'}) as latest:
                dialog._view_research()
                dialog._report_future.result(timeout=5)
                dialog._finish_research_load()
                self.app.processEvents()
                report_dialog = dialog._report_dialog
                self.assertEqual(report_dialog.findChild(QPlainTextEdit).toPlainText(), 'Saved fixture findings')
                self.assertIn('complete', report_dialog.findChild(QLabel).text())
                self.assertEqual(report_dialog.windowModality(), Qt.WindowModality.NonModal)
                self.assertTrue(dialog.isEnabled())
                button = next(item for item in report_dialog.findChildren(QPushButton)
                              if item.text() == 'Review findings for import…')
                with patch.object(dialog, '_import_findings') as review:
                    button.click()
                review.assert_called_once_with('Saved fixture findings')
                report_dialog.reject()
                self.assertIsNone(dialog._report_dialog)
            latest.assert_called_once_with(account.replace('-', ':', 1))
            dialog.deleteLater()
            window._test_close()

    def test_slow_contract_research_load_does_not_block_dialog(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            dialog = ContractsDialog(window, window.host.contracts, account, window.host.research)
            release, started = threading.Event(), threading.Event()
            def slow(_):
                started.set()
                release.wait(5)
                return None
            try:
                with patch.object(window.host.research, 'latest_completed_report', side_effect=slow):
                    before = perf_counter()
                    dialog._view_research()
                    self.assertLess(perf_counter() - before, 1)
                    self.assertTrue(started.wait(1))
                    self.assertTrue(dialog.isEnabled())
            finally:
                release.set()
                dialog._report_future.result(timeout=5)
                dialog._finish_research_load()
                dialog.reject()
                window._test_close()

    def test_closing_contract_tracker_discards_pending_research_result(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            dialog = ContractsDialog(window, window.host.contracts, account, window.host.research)
            release, started = threading.Event(), threading.Event()
            def slow(_):
                started.set()
                release.wait(5)
                return {'report': 'Late result', 'status': 'complete'}
            try:
                with patch.object(window.host.research, 'latest_completed_report', side_effect=slow):
                    dialog._view_research()
                    self.assertTrue(started.wait(1))
                    future = dialog._report_future
                    dialog.reject()
                    self.assertFalse(dialog._report_timer.isActive())
                    release.set()
                    future.result(timeout=5)
                    dialog._finish_research_load()
                    self.assertIsNone(dialog._report_dialog)
            finally:
                release.set()
                window._test_close()

    def test_async_record_save_remains_responsive_and_cannot_cancel_mid_commit(self):
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QDialogButtonBox
        from portfolio_manager.record_form import edit_record
        release, started = threading.Event(), threading.Event()
        observations, calls = [], []
        def save(values, _):
            calls.append(values[0])
            started.set()
            release.wait(5)
            return values[0]
        def attempt_cancel():
            dialog = QApplication.activeModalWidget()
            observations.append((started.is_set(), dialog.isVisible(), dialog.pending))
            dialog.reject()
            observations.append(dialog.isVisible())
            dialog.findChild(QDialogButtonBox).accepted.emit()
            release.set()
        def submit():
            dialog = QApplication.activeModalWidget()
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
            QTimer.singleShot(100, attempt_cancel)
        with ThreadPoolExecutor(max_workers=1) as pool:
            QTimer.singleShot(0, submit)
            saved, result = edit_record(None, 'Fixture', [('Value', 'ready', False)], save, executor=pool)
        self.assertEqual((saved, result), (True, 'ready'))
        self.assertEqual(observations, [(True, True, True), True])
        self.assertEqual(calls, ['ready'])

    def test_async_record_save_error_keeps_input_for_retry(self):
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel, QLineEdit
        from portfolio_manager.record_form import edit_record
        attempts, observations = [], []
        def save(values, _):
            attempts.append(values[0])
            if len(attempts) == 1:
                raise ValueError('Fixture validation failed')
            return values[0]
        def retry():
            dialog = QApplication.activeModalWidget()
            if dialog.pending:
                QTimer.singleShot(20, retry)
                return
            observations.append(dialog.findChild(QLineEdit).text())
            observations.append(any('Fixture validation failed' in label.text() for label in dialog.findChildren(QLabel)))
            dialog.findChild(QLineEdit).setText('corrected')
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        def submit():
            dialog = QApplication.activeModalWidget()
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
            QTimer.singleShot(20, retry)
        with ThreadPoolExecutor(max_workers=1) as pool:
            QTimer.singleShot(0, submit)
            saved, result = edit_record(None, 'Fixture', [('Value', 'original', False)], save, executor=pool)
        self.assertEqual((saved, result), (True, 'corrected'))
        self.assertEqual(observations, ['original', True])
        self.assertEqual(attempts, ['original', 'corrected'])

    def test_async_record_save_start_failure_keeps_form_usable(self):
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel, QLineEdit
        from portfolio_manager.record_form import edit_record
        observations = []
        def submit():
            dialog = QApplication.activeModalWidget()
            buttons = dialog.findChild(QDialogButtonBox)
            buttons.button(QDialogButtonBox.StandardButton.Save).click()
            observations.extend((dialog.pending, buttons.isEnabled(), dialog.findChild(QLineEdit).text(),
                                 any('shutdown' in label.text() for label in dialog.findChildren(QLabel))))
            dialog.reject()
        pool = ThreadPoolExecutor(max_workers=1)
        pool.shutdown()
        QTimer.singleShot(0, submit)
        saved, result = edit_record(None, 'Fixture', [('Value', 'original', False)], lambda *_: None, executor=pool)
        self.assertEqual((saved, result), (False, None))
        self.assertEqual(observations, [False, True, 'original', True])

    def test_contract_tracker_imports_findings_as_unverified(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            dialog = ContractsDialog(window, window.host.contracts, account)
            finding = {'kind': 'fixed', 'title': 'Fixture', 'customer': 'Customer',
                       'source': 'https://example.invalid/listing', 'evidence': {'scope': 'Reported scope'}}
            def fill(parent, title, fields, save, **kwargs):
                return True, save([json.dumps([finding])], False)
            with patch('portfolio_manager.contracts_dialog.edit_record', side_effect=fill):
                dialog._import_findings()
            self.assertEqual(dialog.entry['stage'], 'discovered')
            self.assertEqual(dialog.entry['evidence']['scope'], 'Reported scope')
            self.assertIn('unverified', dialog.status.text())
            self.assertIn('Unverified lead', dialog.preview.toPlainText())
            dialog.reject()
            window._test_close()

    def test_saved_contract_report_can_be_imported_without_duplicates(self):
        from PySide6.QtWidgets import QPushButton
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contract account')
            dialog = ContractsDialog(window, window.host.contracts, account, window.host.research)
            finding = {'kind': 'fixed', 'title': 'Fixture', 'customer': 'Customer',
                       'source': 'https://example.invalid/listing', 'evidence': {'scope': 'Reported scope'}}
            report = 'Review evidence.\n\n```json\n' + json.dumps([finding]) + '\n```\n'
            def review(parent, title, fields, save, **kwargs):
                self.assertEqual(fields[0][1], report)
                return True, save([fields[0][1]], False)
            with patch.object(window.host.research, 'latest_completed_report', return_value={'report': report, 'status': 'complete'}), \
                 patch('portfolio_manager.contracts_dialog.edit_record', side_effect=review):
                dialog._view_research()
                dialog._report_future.result(timeout=5)
                dialog._finish_research_load()
                button = next(item for item in dialog._report_dialog.findChildren(QPushButton)
                              if item.text() == 'Review findings for import…')
                button.click()
                button.click()
            self.assertEqual(len(window.host.contracts.list(account)), 1)
            self.assertEqual(dialog.entry['stage'], 'discovered')
            self.assertEqual(dialog.entry['evidence']['scope'], 'Reported scope')
            self.assertIn('new evidence was not merged', dialog.status.text())
            dialog.reject()
            window._test_close()

    def test_contract_proposal_review_includes_source_and_risk(self):
        from portfolio_manager.contracts import EVIDENCE
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import contract_fixture
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create(niche, 'Contracts')
            ident = window.host.contracts.add(account, kind='fixed', title='Fixture', customer='Customer',
                                              source='https://example.invalid/listing')
            facts = {key: 'Fixture ' + label for key, label in EVIDENCE.items()}
            window.host.contracts.review(account, ident, revision=0, evidence=facts)
            dialog = ContractsDialog(window, window.host.contracts, account)
            sent = []
            dialog.proposal_requested.connect(sent.append)
            with patch('portfolio_manager.contracts_dialog.review_excerpt', return_value='Approved excerpt only') as review:
                dialog._draft()
            self.assertEqual(sent, ['Approved excerpt only'])
            with patch('portfolio_manager.contracts_dialog.review_excerpt', return_value=None):
                dialog._draft()
            self.assertEqual(sent, ['Approved excerpt only'])
            preview = review.call_args.args[1]
            self.assertIn('https://example.invalid/listing', preview)
            self.assertIn('Customer legitimacy', preview)
            self.assertIn('Scams, deposit requests', preview)
            dialog.reject()
            window._test_close()

    def test_contract_account_opens_delivery_editor_with_acceptance_evidence(self):
        from portfolio_manager.contracts_dialog import ContractsDialog
        from portfolio_manager.tests.test_contracts import agreed_fixture, contract_fixture

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = contract_fixture(repo)
            window = self._open_window(repo, root / 'state')
            host = window.host
            account = host.income_accounts.create(niche, 'Contract account')
            row = agreed_fixture(host, account)
            ident = host.contracts.create_delivery(account, row['id'], revision=row['revision'], title='Report',
                                                   scope='Agreed report and acceptance criteria', due='2030-03-03')
            window._entry_future.result(timeout=10)
            window.sync()
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertFalse(window.contract_opportunities.isHidden())
            self.assertTrue(window.job_applications.isHidden())
            dialog = ContractsDialog(window, host.contracts, account)
            self.assertIn('CAD 95', dialog.preview.toPlainText())
            dialog.delivery_selected.connect(window._open_private_project)
            dialog.open_delivery.click()
            private = window.private_project_panel
            self.assertFalse(private.isHidden())
            self.assertIn('Agreed report', private.delivery_info.toPlainText())
            private.notes.setPlainText('Unsaved work notes')
            with patch('portfolio_manager.private_project_panel.edit_record') as edit:
                def accept(parent, title, fields, save):
                    save(['Customer approved report', 'Fixture feedback'], False)
                    return True, None
                edit.side_effect = accept
                private.delivery_acceptance.click()
            self.assertIn('Customer approved report', private.delivery_info.toPlainText())
            self.assertEqual(private.notes.toPlainText(), 'Unsaved work notes')
            private.state.setCurrentIndex(private.state.findData('complete'))
            private.save.click()
            self.assertEqual(host.private_projects.get(ident)['state'], 'complete')
            window._sync_account_tree()
            matches = window.tree.findItems('Report', Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive, 0)
            completed, = [item for item in matches if item.data(0, ROLE) == 'private-project:' + ident]
            self.assertEqual(completed.text(1), '100%')
            window.visibility_filters['finished'].setChecked(False)
            self.assertTrue(completed.isHidden())
            window.visibility_filters['finished'].setChecked(True)
            window.visibility_filters['account'].setChecked(False)
            window.visibility_filters['finite'].setChecked(False)
            self.assertFalse(completed.isHidden())
            self.assertFalse(completed.parent().isHidden())
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertIn('Completed private project: Report', window.account_history.toPlainText())
            with patch('portfolio_manager.workspace_window.QInputDialog.getItem', return_value=('1. Report', True)):
                window.completed_private.click()
            self.assertEqual(window.workspace_state['selection'], 'private-project:' + ident)
            self.assertFalse(window.private_project_panel.isHidden())
            dialog.deleteLater()
            window._test_close()

    def test_channel_history_shows_publications_metrics_and_opt_in_review(self):
        from portfolio_manager.content_dialog import ContentDialog
        from portfolio_manager.schedule_dialog import ScheduleDialog
        from portfolio_manager.tests.test_content_history import content_fixture, receipt_fixture

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            niche = content_fixture(repo)
            window = self._open_window(repo, root / 'state')
            host = window.host
            account = host.income_accounts.create(niche, 'Fixture channel')
            project, url = receipt_fixture(host, account)
            history = host.content_history
            piece = history.save_piece(account, title='Fixture release', method='Original production',
                                       source='work/source.md', project_id=project)
            publication = history.publish(account, piece, platform='Video', url=url, published_on='2026-01-01',
                                          evidence='Fixture completion', receipt=True)
            history.observe(account, publication, observed_on='2026-01-07',
                            metrics={'views': 123}, evidence='Fixture dashboard')
            window._entry_future.result(timeout=10)
            window.sync()
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertFalse(window.content_history.isHidden())
            dialog = ContentDialog(window, history, account)
            self.assertIn(url, dialog.details.toPlainText())
            self.assertIn('Unverified', dialog.summary.toPlainText())
            self.assertIn('Views  123', dialog.summary.toPlainText())
            schedule = ScheduleDialog(window, host.schedules, account)
            schedule.kind.setCurrentIndex(schedule.kind.findData('content'))
            self.assertFalse(schedule.enabled.isChecked())
            with patch.object(host.conversations, 'send') as send:
                window.conversation_panel.analyze_content_results(account, 'Approved sample: 123 views')
                self.assertTrue(send.call_args.args[2].endswith('Approved sample: 123 views'))
            dialog.deleteLater()
            schedule.deleteLater()
            window._test_close()

    def test_mail_assignment_creates_and_opens_one_private_account_project(self):
        from PySide6.QtWidgets import QInputDialog
        from portfolio_manager.communications import _message
        from portfolio_manager.tests.test_communications import FOLLOWUP, ORIGINAL

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'FAKE-001')
            window = self._open_window(repo, root / 'state')
            host = window.host
            account = host.income_accounts.create('N-demo', 'Fixture account')
            message = _message(ORIGINAL, 'private-source', '1:1')
            followup = _message(FOLLOWUP, 'private-source', '1:2')
            host.communications.fetcher = lambda *args: [message, followup]
            host.communications.check(account, 'mail.example.test', 'owner@example.test',
                                      'INBOX', 'synthetic').result(timeout=5)
            window._entry_future.result(timeout=10)
            window.sync()
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            inbox = window.communications_panel
            inbox.toggle.setChecked(True)
            inbox.messages.setCurrentIndex(next(index for index in range(inbox.messages.count())
                                                if inbox.messages.itemData(index)['id'] == message[0]))
            with patch.object(QInputDialog, 'getText', side_effect=[('Reviewed project', True), ('2030-02-01', True)]):
                inbox.save_assignment.click()
            self.assertEqual(len(host.private_projects.list()), 1)
            self.assertIn('private project is ready', inbox.status.text())
            inbox.project.click()
            private = window.private_project_panel
            self.assertFalse(private.isHidden())
            selection = window.workspace_state['selection']
            self.assertTrue(selection.startswith('private-project:'))
            self.assertEqual(window.tree.currentItem().parent().data(0, ROLE), account.replace('-', ':', 1))
            self.assertEqual(private.title.text(), 'Reviewed project')
            self.assertEqual(private.due.text(), '2030-02-01')
            self.assertFalse(window.conversation_panel.isHidden())
            self.assertFalse(window.conversation_panel.private_notice.isHidden())
            private.state.setCurrentIndex(private.state.findData('working'))
            private.progress.setValue(35)
            private.platforms.setText('Godot, GitHub')
            private.notes.setPlainText('Private acceptance evidence')
            private.save.click()
            window.sync()
            self.assertIn('Working', window.tree.currentItem().text(0))
            self.assertIn('35% estimated', window.tree.currentItem().text(0))
            self.assertEqual(window.tree.currentItem().data(0, ROLE + 5),
                             ('finite', ['Godot', 'GitHub']))
            private.notes.setPlainText('Private acceptance evidence with pending notes')
            host.communications.save_assignment(account, followup[0], 'Changed terms', '2030-02-03')
            window._sync_account_tree()
            self.assertIn('Changed terms', private.source.text())
            self.assertEqual(private.notes.toPlainText(), 'Private acceptance evidence with pending notes')
            private.accept_source.click()
            self.assertEqual(private.due.text(), '2030-02-03')
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            self.assertTrue(private.isHidden())
            self.assertEqual(private.notes.toPlainText(), '')
            inbox.project.click()
            self.assertEqual(window.workspace_state['selection'], selection)
            self.assertEqual(private.notes.toPlainText(), 'Private acceptance evidence with pending notes')
            self.assertEqual(len(host.private_projects.list()), 1)
            self.assertFalse(window.private_creation_actions.isHidden())
            window.creation_name.setText('Assignment follow-up')
            window.creation_idea.setPlainText('Keep this inside the private workspace.')
            window._new_private_subproject()
            self.assertEqual(window.tree.currentItem().parent().data(0, ROLE), selection)
            self.assertEqual(private.title.text(), 'Assignment follow-up')
            self.assertEqual(private.notes.toPlainText(), 'Keep this inside the private workspace.')
            window.creation_name.setText('Ongoing support')
            previous = window.workspace_state['selection']
            window._new_income_account()
            self.assertEqual(window.tree.currentItem().parent().data(0, ROLE), previous)
            window._test_close()

    def test_private_project_can_start_and_display_background_draft(self):
        from PySide6.QtWidgets import QDialog, QInputDialog
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'FAKE-001')
            window = self._open_window(repo, root / 'state')
            host = window.host
            account = host.income_accounts.create('N-demo', 'Account')
            ident = 'c' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,?,NULL,'working','','fixture')''', (ident, account, 'Task'))
            window._sync_account_tree()
            self.assertTrue(window.select('private-project:' + ident))
            panel = window.private_project_panel
            with patch.object(host.private_drafts, 'turn', return_value={'kind': 'result', 'summary': 'Draft text'}), \
                 patch.object(QInputDialog, 'getMultiLineText', return_value=('Approved task', True)):
                panel.start_draft.click()
                deadline = time.monotonic() + 5
                while host.private_drafts.latest(ident)['status'] in {'queued', 'running'} and time.monotonic() < deadline:
                    time.sleep(.02)
                panel._refresh_draft()
            self.assertEqual(host.private_drafts.latest(ident)['status'], 'complete')
            self.assertIn('Unverified draft saved in private project files', panel.draft_status.text())
            files = list(host.private_projects.work_folder(ident).glob('draft-*.md'))
            self.assertEqual(len(files), 1)
            with patch('portfolio_manager.private_project_panel.QFileDialog.getOpenFileName', return_value=(str(files[0]), '')), \
                 patch('portfolio_manager.excerpt_dialog.review_excerpt', return_value='Reviewed portion'), \
                 patch.object(QInputDialog, 'getMultiLineText', return_value=('Revise it', True)), \
                 patch.object(host.private_drafts, 'turn', return_value={'kind': 'result', 'summary': 'Updated draft'}) as turn:
                panel.continue_draft.click()
                deadline = time.monotonic() + 5
                while host.private_drafts.latest(ident)['status'] in {'queued', 'running'} and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertIn('Reviewed portion', turn.call_args.args[2])
                self.assertNotIn('Draft text', turn.call_args.args[2])
            self.assertEqual(len(list(host.private_projects.work_folder(ident).glob('draft-*.md'))), 2)
            result = json.dumps({'files': [{'path': 'hello.py', 'content': 'print(1)\n'},
                                           {'path': 'test_hello.py', 'content': 'import unittest\n'}], 'notes': 'Unverified'})
            panel._refresh_draft()
            host.private_drafts._recovery_stop.set()
            host.private_drafts._recovery_thread.join(timeout=2)
            with patch.object(host.private_drafts, 'turn', return_value={'kind': 'result', 'summary': result}), \
                 patch.object(QInputDialog, 'getMultiLineText', return_value=('Prepare files', True)), \
                 patch.object(host.private_drafts, '_enqueue_application'), \
                 patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1):
                panel.start_files.click()
                deadline = time.monotonic() + 5
                while host.private_drafts.latest(ident)['status'] in {'queued', 'running'} and time.monotonic() < deadline:
                    time.sleep(.02)
            bundle = host.private_projects.work_folder(ident) / ('draft-files-' + host.private_drafts.latest(ident)['id'])
            self.assertEqual((bundle / 'hello.py').read_text(), 'print(1)\n')
            with host.coordinator._database(write=True) as db:
                db.execute('UPDATE private_draft_jobs SET auto_apply=0 WHERE project_id=?', (ident,))
            panel._refresh_draft()
            with patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1):
                panel.check_files.click()
                panel.check_futures[ident].result(timeout=10)
                panel._refresh_draft()
            self.assertIn('not independent assurance', panel.draft_status.text())
            with patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Rejected):
                panel.apply_files.click()
            self.assertFalse((host.private_projects.work_folder(ident) / 'hello.py').exists())
            with patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted):
                panel.apply_files.click()
            self.assertEqual((host.private_projects.work_folder(ident) / 'hello.py').read_text(), 'print(1)\n')
            private_file = host.private_projects.work_folder(ident) / 'hello.py'
            replacement = json.dumps({'files': [
                {'path': 'hello.py', 'content': 'print("updated")\n'},
                {'path': 'test_update.py', 'content': 'import unittest\nclass T(unittest.TestCase):\n def test_ok(self): self.assertTrue(True)\n'}],
                'notes': 'Updated the selected private file.'})
            with patch('portfolio_manager.private_project_panel.QFileDialog.getOpenFileName',
                       return_value=(str(private_file), '')), \
                 patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted), \
                 patch.object(QInputDialog, 'getMultiLineText', return_value=('Update the file', True)), \
                 patch.object(host.private_drafts, 'turn', return_value={'kind': 'result', 'summary': replacement}) as turn, \
                 patch.object(host.private_drafts, '_enqueue_application'), \
                 patch('portfolio_manager.development.BubblewrapVerifier.run', return_value=1), \
                 patch('portfolio_manager.runner_wsl._owner_config', return_value=None):
                panel.replace_private_file.click()
                deadline = time.monotonic() + 5
                while host.private_drafts.latest(ident)['status'] in {'queued', 'running'} and time.monotonic() < deadline:
                    time.sleep(.02)
            self.assertIn('replacement_target', turn.call_args.args[2])
            self.assertIn('hello.py', turn.call_args.args[2])
            with host.coordinator._database(write=True) as db:
                db.execute('UPDATE private_draft_jobs SET auto_apply=0 WHERE project_id=?', (ident,))
            panel._refresh_draft()
            with patch.object(QDialog, 'exec', return_value=QDialog.DialogCode.Accepted):
                panel.apply_files.click()
            self.assertEqual(private_file.read_text(), 'print("updated")\n')
            self.assertEqual(host.private_drafts.latest(ident)['auto_apply'], 2)
            self.assertFalse(panel.restore_file.isHidden())
            from PySide6.QtWidgets import QMessageBox
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                panel.restore_file.click()
            self.assertEqual(private_file.read_text(), 'print(1)\n')
            window._test_close()

    def test_private_draft_activity_appears_in_working_projects_without_exposing_task(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'FAKE-001')
            window = self._open_window(repo, root / 'state')
            host = window.host
            account = host.income_accounts.create('N-demo', 'Account')
            ident = 'd' * 32
            with host.coordinator._database(write=True) as db:
                db.execute('''INSERT INTO private_account_projects
                    (id,account_id,thread_key,title,due_date,state,notes,source_version)
                    VALUES (?,?,NULL,?,NULL,'planned','','fixture')''', (ident, account, 'Private task'))
            with patch.object(host.private_drafts, '_enqueue'):
                job = host.private_drafts.start(ident, 'Sensitive owner task')
            window._sync_account_tree()
            self.assertTrue(window.select('business_portfolio/niches'))
            rows = window._working_rows(set())
            item = next(row for row in rows if row[1] == ident)
            self.assertIn('Private draft: Queued', item[5])
            self.assertNotIn('Sensitive owner task', item[5])
            host.private_drafts._update(job, status='failed', detail='Fixture failure')
            window._sync_account_tree()
            item = next(row for row in window._working_rows(set()) if row[1] == ident)
            self.assertIn('Private draft: Failed', item[5])
            window._working_list_dirty = True
            window._sync_working_projects()
            listed = next(window.working_projects_list.item(index) for index in range(window.working_projects_list.count())
                          if window.working_projects_list.item(index).data(ROLE) == 'private-project:' + ident)
            window.working_projects_list.itemClicked.emit(listed)
            self.assertEqual(window.workspace_state['selection'], 'private-project:' + ident)
            window._test_close()

    def test_project_effort_edit_updates_record_and_working_list(self):
        from PySide6.QtWidgets import QInputDialog
        from business_portfolio.tools.build_browser import parse_project
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            path = _record(repo, 'FAKE-001').relative_to(repo).as_posix()
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(path))
            with patch.object(QInputDialog, 'getText', return_value=('14.5', True)):
                window.edit_project_effort.click()
            window._project_field_edit.result(timeout=10)
            window.sync()
            meta, _ = parse_project((repo / path).read_text(encoding='utf-8'))
            self.assertEqual(meta['estimated_effort_hours'], 14.5)
            self.assertEqual(meta['effort_estimate_source'], 'owner')
            window._working_records = None
            row = next(item for item in window._working_rows({'FAKE-001'}) if item[1] == 'FAKE-001')
            self.assertIn('~14.5 hours estimated', row[5])
            window._test_close()

    def test_project_priority_edit_is_used_for_the_next_claim(self):
        from PySide6.QtWidgets import QInputDialog
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            first = _record(repo, 'FAKE-001').relative_to(repo).as_posix()
            _record(repo, 'FAKE-002')
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(first))
            with patch.object(QInputDialog, 'getItem', return_value=('P3', True)):
                window.edit_project_priority.click()
            window._project_field_edit.result(timeout=10)
            window.sync()
            self.assertEqual(window.edit_project_priority.text(), 'Priority P3…')
            coordinator = window.host.coordinator
            worker = coordinator.register('demo', kind='manual')
            self.assertEqual(coordinator.claim(worker['id'])['project_id'], 'FAKE-002')
            window._test_close()

    def test_account_browser_preview_follows_only_the_selected_account(self):
        from PySide6.QtWidgets import QInputDialog

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            project = _record(repo, 'DEMO-104').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            panel = window.account_browser_panel
            first = window.host.income_accounts.create('N-demo', 'First account')
            second = window.host.income_accounts.create('N-demo', 'Second account')
            self.assertTrue(window.select(first.replace('-', ':', 1)))
            self.assertFalse(panel.isHidden())
            panel.toggle.click()
            future = Future()
            with patch.object(window.host.account_browsers, 'navigate', return_value=future) as navigate, patch.object(
                    window.host.account_browsers, 'status', return_value='busy') as status:
                panel.url.setText('https://example.invalid/first')
                panel.open_page.click()
                navigate.assert_called_once_with(first, 'https://example.invalid/first')
                future.set_result({'text': 'First account preview', 'title': 'First page',
                                   'observation': 'fixture-observation', 'download_links': [
                                       {'element': 4, 'label': 'Receipt', 'url': 'https://example.invalid/receipt'}]})
                status.return_value = 'open'
                panel.refresh()
                self.assertEqual(panel.page_text.toPlainText(), 'First account preview')
                with patch.object(window.host.account_browsers, 'share_with_agent') as share:
                    self.assertFalse(panel.agent_share.isChecked())
                    panel.agent_share.setChecked(True)
                    share.assert_called_once_with(first, True)
                with patch('portfolio_manager.account_browser_panel.QInputDialog.getItem') as choose, patch.object(
                        window.host.account_browsers, 'follow_link') as follow:
                    choose.return_value = ('1. Receipt · https://example.invalid/receipt', False)
                    panel.open_link.trigger()
                    follow.assert_not_called()
                    choose.return_value = ('1. Receipt · https://example.invalid/receipt', True)
                    follow.return_value = Future()
                    panel.open_link.trigger()
                    follow.assert_called_once_with(first, 'fixture-observation', 4)
                    panel.future = None
                with patch('portfolio_manager.account_browser_panel.review_excerpt') as review, patch.object(
                        window.host.conversations, 'send') as send:
                    review.return_value = None
                    panel.review_page.trigger()
                    send.assert_not_called()
                    review.return_value = 'Approved page excerpt'
                    panel.review_page.trigger()
                    send.assert_called_once()
                    _, scope, prompt = send.call_args.args
                    self.assertEqual(scope, 'account:' + first)
                    self.assertIn('untrusted website data', prompt)
                    self.assertIn('Approved page excerpt', prompt)
                    self.assertNotIn('First account preview', prompt)
                with patch.object(QInputDialog, 'getItem') as choose, patch.object(
                        window.host.account_browsers, 'download') as download:
                    choose.side_effect = lambda *args, **kw: (args[3][0], False)
                    panel.download_link.trigger()
                    download.assert_not_called()
                    choose.side_effect = lambda *args, **kw: (args[3][0], True)
                    transfer = Future()
                    download.return_value = transfer
                    panel.download_link.trigger()
                    download.assert_called_once_with(first, 'fixture-observation', 4)
                    transfer.set_result({'download': 'receipt.txt', 'bytes': 18})
                    panel.refresh()
                    self.assertIn('Saved receipt.txt', panel.status.text())
            self.assertTrue(window.select(second.replace('-', ':', 1)))
            self.assertEqual(panel.account, second)
            self.assertEqual(panel.page_text.toPlainText(), '')
            future = Future()
            self.assertTrue(panel.manual_sign_in.isEnabled())
            with patch.object(window.host.account_browsers, 'sign_in', return_value=future) as sign_in, patch.object(
                    window.host.account_browsers, 'status', return_value='busy') as status:
                panel.url.setText('https://example.invalid/sign-in')
                panel.manual_sign_in.trigger()
                sign_in.assert_called_once_with(second, 'https://example.invalid/sign-in')
                future.set_result({'manual': True})
                status.return_value = 'manual'
                panel.refresh()
                self.assertIn('separate account browser window', panel.status.text())
                self.assertFalse(panel.inspect.isEnabled())
                self.assertTrue(panel.close_browser.isEnabled())
            self.assertTrue(window.select(project))
            self.assertTrue(panel.isHidden())
            window._test_close()

    def test_pending_project_approval_opens_outside_settings(self):
        from portfolio_manager.approval_popup import ApprovalPopup
        from PySide6.QtWidgets import QPlainTextEdit

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-104')
            window = self._open_window(repo, root / 'state')
            coordinator = window.host.coordinator
            popup = ApprovalPopup(window, coordinator)
            popup.timer.stop()
            try:
                worker = coordinator.register('demo', kind='background', project_id='DEMO-104')
                claim = coordinator.claim(worker['id'])
                request = coordinator.request_human(worker['id'], claim['lease_token'],
                    action='Upload fixture', reason='Owner review required', scope='POST synthetic endpoint')
                popup.refresh()
                popup.poll.result(timeout=5)
                popup.refresh()
                self.assertIsNotNone(popup.dialog)
                self.assertIn('POST synthetic endpoint', popup.dialog.findChild(QPlainTextEdit).toPlainText())
                next(button for button in popup.buttons.buttons() if button.text() == 'Deny').click()
                popup.decision.result(timeout=5)
                popup.refresh()
                self.assertIsNone(popup.dialog)
                self.assertIn(request['id'], popup.seen)
                self.assertIsNone(coordinator.next_approval())
            finally:
                popup.close()
                window._test_close()

    def test_account_upload_requires_a_second_owner_confirmation(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox

        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-104')
            window = self._open_window(repo, root / 'state')
            panel = window.account_browser_panel
            account = window.host.income_accounts.create('N-demo', 'Fixture account')
            self.assertTrue(window.select(account.replace('-', ':', 1)))
            stage = Future()
            sent = Future()
            with patch.object(window.host.account_browsers, 'status', return_value='open'), patch.object(
                    window.host.account_browsers, 'stage_upload', return_value=stage) as prepare, patch.object(
                    window.host.account_browsers, 'send_upload', return_value=sent) as send, patch.object(
                    QFileDialog, 'getOpenFileName', return_value=(str(root / 'fixture.txt'), '')):
                panel._display({'observation': 'fixture-observation', 'upload_targets': [
                    {'element': 8, 'label': 'Fixture upload', 'destination': 'https://example.invalid/upload'}]})
                panel.refresh()
                panel.attach_file.trigger()
                prepare.assert_called_once_with(account, 'fixture-observation', 8, str(root / 'fixture.txt'))
                self.assertFalse(panel.approve_upload.isEnabled())
                review = {'upload_review': 'test-review', 'file': 'fixture.txt', 'bytes': 7,
                          'sha256': '0' * 64, 'destination': 'https://example.invalid/upload',
                          'field': 'document', 'csrf': 1}
                stage.set_result(review)
                panel.refresh()
                self.assertTrue(panel.approve_upload.isEnabled())
                send.assert_not_called()
                with patch.object(QMessageBox, 'exec', return_value=QMessageBox.StandardButton.Cancel):
                    panel.approve_upload.trigger()
                send.assert_not_called()
                self.assertFalse(panel.approve_upload.isEnabled())
                panel._display(review)
                panel.refresh()
                with patch.object(QMessageBox, 'exec', return_value=QMessageBox.StandardButton.Ok):
                    panel.approve_upload.trigger()
                send.assert_called_once_with(account, 'test-review')
                sent.set_result({'upload_acknowledged': 'fixture.txt', 'http_status': 201})
                panel.refresh()
                self.assertIn('site acknowledged fixture.txt', panel.status.text())
            window._test_close()

    def test_account_tree_selection_and_independent_scoped_filters(self):
        from business_portfolio.tools.build_browser import parse_project
        from portfolio_manager.project_management import create_project
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            unrelated = _record(repo, 'DEMO-097').relative_to(repo).as_posix()
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            accounts = window.host.income_accounts
            ident = accounts.create('N-demo', 'Tool Account', platforms=['GitHub'])
            selection = ident.replace('-', ':', 1)
            niche = 'business_portfolio/niches/demo'
            parent = create_project(repo, niche, 'Tool', accounts=accounts, account_id=ident)
            child = create_project(repo, niche, 'Plugin', accounts=accounts, parent_project=parent['id'])
            subsidiary = accounts.create('N-demo', 'Plugin franchise', parent_id=child['id'])
            subsidiary_selection = subsidiary.replace('-', ':', 1)
            accounts.update_status(subsidiary, 'active', expected='planning')
            path = repo / child['path']
            meta, body = parse_project(path.read_text(encoding='utf-8'))
            meta.update(platforms_proposed=['Godot', 'GitHub'], due_date='2000-01-01')
            path.write_text('---\n' + json.dumps(meta) + '\n---\n\n' + body, encoding='utf-8')
            window.host.workspaces.set_project_working(child['id'], True)
            window.host.workspaces.set_project_working('DEMO-097', True)
            window._sync_account_tree()
            window._refresh_after_edit(selection)
            window._entry_future.result(timeout=10)
            window.sync()
            window.sync()
            self.assertTrue(window.select(child['path']))
            child_item = window.tree.currentItem()
            self.assertEqual(child_item.parent().parent().data(0, ROLE), selection)
            self.assertEqual(child_item.child(0).data(0, ROLE), subsidiary_selection)
            scoped = window._working_rows({child['id']})
            self.assertNotIn(subsidiary_selection, {row[2] for row in scoped})
            self.assertIn('Overdue', child_item.text(0))
            window.visibility_filters['account'].setChecked(False)
            window.visibility_filters['finished'].setChecked(False)
            self.assertTrue(child_item.child(0).isHidden())
            self.assertFalse(child_item.isHidden())
            self.assertFalse(child_item.parent().isHidden())
            self.assertFalse(child_item.parent().parent().isHidden())
            self.assertTrue(window.select(selection))
            self.assertEqual(window.host.context_info(window.workspace_state)['kind'], 'account')
            listed = {window.working_projects_list.item(i).data(ROLE)
                      for i in range(window.working_projects_list.count())}
            self.assertIn(child['path'], listed)
            self.assertNotIn(unrelated, listed)
            window.visibility_filters['finite'].setChecked(False)
            self.assertTrue(child_item.isHidden())
            self.assertIn(child['path'], {window.working_projects_list.item(i).data(ROLE)
                                         for i in range(window.working_projects_list.count())})
            window.working_projects_list.itemClicked.emit(next(
                window.working_projects_list.item(i) for i in range(window.working_projects_list.count())
                if window.working_projects_list.item(i).data(ROLE) == child['path']))
            self.assertFalse(child_item.isHidden())
            self.assertTrue(window.visibility_filters['finite'].isChecked())
            self.assertEqual(window.tree.currentItem().data(0, ROLE), child['path'])
            self.assertTrue(window.select(selection))
            window._test_close()
            reopened = self._open_window(repo, root / 'state')
            self.assertEqual(reopened.workspace_state['selection'], selection)
            self.assertEqual(reopened.tree.currentItem().data(0, ROLE), selection)
            reopened._test_close()

    def test_nested_project_is_shown_below_parent_and_can_be_selected(self):
        from portfolio_manager.project_management import create_project
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-095')
            self._copy_templates(repo)
            niche = 'business_portfolio/niches/demo'
            parent = create_project(repo, niche, 'Parent')
            child = create_project(repo, niche, 'Child', parent_project=parent['id'])
            from business_portfolio.tools.build_browser import parse_project
            child_path = repo / child['path']
            meta, body = parse_project(child_path.read_text(encoding='utf-8'))
            meta['original_discovery_due_date'] = '2026-01-15'
            meta['due_date'] = '2030-01-01'
            meta['deadline_history'] = [{'previous_due_date': '2026-01-15', 'due_date': '2030-01-01',
                                         'changed_at': '2026-02-01T00:00:00+00:00'}]
            child_path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body +
                                  '\n## Deadline planning rationale\n\nFixture schedule depends on available capacity.\n', encoding='utf-8')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(child['path']))
            item = window.tree.currentItem()
            self.assertEqual(item.data(0, ROLE), child['path'])
            self.assertEqual(item.parent().data(0, ROLE), parent['path'])
            self.assertTrue(item.parent().isExpanded())
            self.assertIn('2030-01-01', window.deadline_label.text())
            self.assertIn('2026-01-15 → 2030-01-01', window.deadline_label.toolTip())
            self.assertIn('2026-01-15 UTC', window.deadline_rationale.text())
            self.assertIn('Fixture schedule depends', window.deadline_rationale.text())
            self.assertIn('unverified', window.deadline_rationale.text())
            self.assertTrue(window.select(parent['path']))
            self.assertTrue(window.deadline_rationale.isHidden())
            self.assertEqual(window.deadline_label.toolTip(), '')
            self.assertNotIn('Fixture schedule depends', window.deadline_rationale.text())
            window._test_close()

    def test_working_projects_persist_and_open_in_tree(self):
        from PySide6.QtWidgets import QProgressBar
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            one = _record(repo, 'DEMO-090').relative_to(repo).as_posix()
            two = _record(repo, 'DEMO-091').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(one))
            self.assertFalse(window.project_working.isHidden())
            self.assertFalse(window.project_working.isChecked())
            tree_root = window.tree.topLevelItem(0)
            window.project_working.setChecked(True)
            self.assertIs(window.tree.topLevelItem(0), tree_root)
            self.assertEqual(window.working_projects_list.count(), 1)
            self.assertEqual(window.working_projects_list.item(0).text(), '')
            self.assertIn('Fictional DEMO-090', window.working_projects_list.item(0).data(Qt.ItemDataRole.AccessibleTextRole))
            row = window.working_projects_list.itemWidget(window.working_projects_list.item(0))
            self.assertIsNotNone(row.findChild(QProgressBar))
            self.assertTrue(window.select(two))
            self.assertFalse(window.project_working.isChecked())
            self.assertEqual(window.working_projects_list.count(), 1)
            self.assertIn('Fictional DEMO-091', window.working_projects_list.item(0).data(Qt.ItemDataRole.AccessibleTextRole))
            self.assertTrue(window.select('business_portfolio/niches'))
            window.working_projects_list.itemClicked.emit(window.working_projects_list.item(0))
            self.assertEqual(window.workspace_state['selection'], one)
            self.assertEqual(window.tree.currentItem().data(0, ROLE), one)
            window._test_close()
            reopened = self._open_window(repo, root / 'state')
            self.assertEqual(reopened.working_projects_list.count(), 1)
            self.assertTrue(reopened.select(one))
            self.assertTrue(reopened.project_working.isChecked())
            reopened.project_working.setChecked(False)
            self.assertTrue(reopened.select('business_portfolio/niches'))
            self.assertEqual(reopened.working_projects_list.count(), 0)
            reopened._test_close()

    def test_working_projects_show_managed_worker_state_and_task(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            path = _record(repo, 'DEMO-090').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(path))
            window._managed_project_values = {'DEMO-090': {
                'status': 'waiting', 'worker_id': 'worker-1',
                'current_task': {'title': 'Prepare draft'}, 'checkpoint': 'Awaiting review',
                'first_worker_claimed_at': 946684800.0}}
            rows = window._working_rows(set())
            self.assertEqual(len(rows), 1)
            self.assertIn('Waiting', rows[0][5])
            self.assertIn('Task: Prepare draft', rows[0][5])
            self.assertIn('Worker: worker-1', rows[0][5])
            self.assertIn('Checkpoint: Awaiting review', rows[0][5])
            self.assertIn('First worker claim 2000-01-01 (UTC)', rows[0][5])

            window._test_close()

    def test_working_projects_prioritize_active_work_deadlines_and_active_accounts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            for ident in ('DEMO-090', 'DEMO-091', 'DEMO-092'):
                _record(repo, ident)
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Active account')
            with window.host.coordinator._database(write=True) as db:
                db.execute("UPDATE income_accounts SET status='active' WHERE id=?", (account,))
            paused = window.host.income_accounts.create('N-demo', 'Paused account')
            window.host.income_accounts.update_status(paused, 'paused', expected='planning')
            discontinued = window.host.income_accounts.create('N-demo', 'Discontinued account')
            window.host.income_accounts.update_status(discontinued, 'discontinued', expected='planning')
            window._account_rows = window.host.income_accounts.list()
            projects, paths = window._working_record_catalog()
            projects['DEMO-090'].update(title='Alphabetically first', due_date='2099-01-01')
            projects['DEMO-091'].update(title='Overdue task', due_date='2001-01-01')
            projects['DEMO-092'].update(title='No deadline', due_date=None)
            self.assertTrue(window.select('business_portfolio/niches'))
            rows = window._working_rows({'DEMO-090', 'DEMO-091', 'DEMO-092'})
            self.assertEqual([row[1] for row in rows], ['DEMO-091', 'DEMO-090', 'DEMO-092'])
            self.assertIn('Overdue', rows[0][5])
            self.assertFalse({account, paused, discontinued} & {row[1] for row in rows})
            window._test_close()

    def test_working_projects_wrap_at_list_width_after_resize(self):
        from PySide6.QtWidgets import QLabel, QProgressBar
        from business_portfolio.tools.build_browser import parse_project
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            record = _record(repo, 'DEMO-093')
            meta, body = parse_project(record.read_text(encoding='utf-8'))
            meta['title'] = 'An exceptionally long project name with many words that should stay inside the list'
            record.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(record.relative_to(repo).as_posix()))
            window.project_working.setChecked(True)
            window.show()
            for width in (300, 420, 300):
                window.working_projects_list.setFixedWidth(width)
                self.app.processEvents()
                listing = window.working_projects_list
                listing.resize_project_rows()
                self.app.processEvents()
                item = listing.item(0)
                row = listing.itemWidget(item)
                label = row.findChild(QLabel, 'working_project_name')
                bar = row.findChild(QProgressBar)
                summary = row.findChild(QLabel, 'working_project_summary')
                self.assertFalse(label.wordWrap())
                self.assertIn('Phase ', summary.text())
                self.assertIsNone(row.findChild(QLabel, 'working_project_estimate'))
                self.assertNotIn('estimate', bar.format().casefold())
                self.assertLessEqual(row.width(), listing.viewport().width())
                self.assertLessEqual(bar.geometry().right(), row.width())
                self.assertEqual(listing.horizontalScrollBar().maximum(), 0)
                self.assertLessEqual(item.sizeHint().height(), 60)
            window._test_close()

    def test_account_child_completion_refreshes_parent_progress(self):
        from business_portfolio.tools.build_browser import parse_project
        from portfolio_manager.project_management import create_project
        from portfolio_manager.project_lifecycle import set_phase
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-096')
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            accounts = window.host.income_accounts
            account = accounts.create('N-demo', 'Account')
            parent = create_project(repo, 'business_portfolio/niches/demo', 'Parent', accounts=accounts, account_id=account)
            child = create_project(repo, 'business_portfolio/niches/demo', 'Child', accounts=accounts, parent_project=parent['id'])
            for project, phase in ((parent, 'working_phase_2'), (child, 'working_phase_4')):
                path = repo / project['path']
                meta, body = parse_project(path.read_text(encoding='utf-8'))
                meta.update(project_phase=phase, draft=False)
                path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            window._entries_ready = False
            window._entry_future = window._pool.submit(window._load_navigation_entries, repo)
            window._entry_future.result(timeout=10)
            window.sync()
            self.assertTrue(window.select(parent['path']))
            before = next(row for row in window._working_rows(set()) if row[1] == parent['id'])
            self.assertEqual(before[3], 50)
            set_phase(repo, child['path'], 'complete', actor='codex', description='Fixture completion',
                      evidence='Fixture verified', sale_urls=['https://example.test/access'],
                      marketing_urls=['https://example.test/promo'], accounts=accounts)
            from PySide6.QtTest import QTest
            window._next_signature_check = 0
            deadline = perf_counter() + 10
            after = before
            while perf_counter() < deadline and after[3] != 62:
                window.sync()
                QTest.qWait(25)
                after = next(row for row in window._working_rows(set()) if row[1] == parent['id'])
            self.assertEqual(after[3], 62)
            snapshot = Future()
            snapshot.set_result({'projects': [{'project_id': parent['id'], 'progress_pct': 37.5}]})
            window._milestone_future = snapshot
            window._next_milestone_check = float('inf')
            window._refresh_milestone_progress()
            row = next(row for row in window._working_rows(set()) if row[1] == parent['id'])
            self.assertIn('37.5% of milestone weight verified', row[5])
            self.assertEqual(row[3], 62)
            invalidated = Future()
            invalidated.set_result({'projects': [{'project_id': parent['id'], 'progress_pct': 0}]})
            window._milestone_future = invalidated
            window._refresh_milestone_progress()
            self.assertIn('0% of milestone weight verified',
                          next(row for row in window._working_rows(set()) if row[1] == parent['id'])[5])
            failed = Future()
            failed.set_exception(OSError('Fixture coordinator unavailable'))
            window._milestone_future = failed
            window._refresh_milestone_progress()
            self.assertEqual(window._milestone_values, {})
            self.assertNotIn('milestone weight verified',
                             next(row for row in window._working_rows(set()) if row[1] == parent['id'])[5])
            window._test_close()

    def test_project_without_deadline_is_identified_in_tree(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'DEMO-096')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(record.relative_to(repo).as_posix()))
            meta = window._current_project()[2]
            label, tooltip, _ = window._project_tree_details(meta, '', 'working_phase_2')
            self.assertIn('No deadline', label)
            self.assertIn('No deadline set', tooltip)
            rows = window._working_rows(set())
            self.assertEqual([row[1] for row in rows], ['DEMO-096'])
            self.assertIn('No deadline', rows[0][5])

            window._test_close()

    def test_nested_progress_counts_each_project_once(self):
        from portfolio_manager.workspace_window import hierarchy_project_progress
        projects = {'P': {'id': 'P', 'workflow_version': 3, 'project_phase': 'working_phase_2'},
                    'C': {'id': 'C', 'parent_project': 'P', 'workflow_version': 3, 'project_phase': 'working_phase_3'},
                    'G': {'id': 'G', 'parent_project': 'C', 'workflow_version': 3, 'project_phase': 'working_phase_4'}}
        paths = {'P': ('p', 'Phase 2 completion estimate: 0%'),
                 'C': ('c', 'Phase 3 completion estimate: 0%'),
                 'G': ('g', 'Phase 4 completion estimate: 0%')}
        self.assertEqual(hierarchy_project_progress('P', projects, paths), (50, True))
        self.assertEqual(hierarchy_project_progress('C', projects, paths), (62, True))
        receipts = [{'id': 'DONE', 'parent_project': 'C'}, {'id': 'C', 'parent_project': 'P'}]
        self.assertEqual(hierarchy_project_progress('P', projects, paths, receipts), (62, True))
        paths['G'] = ('g', '')
        self.assertEqual(hierarchy_project_progress('P', projects, paths), (50, False))
        projects['P']['project_phase'] = 'complete'
        projects['C']['project_phase'] = 'complete'
        projects['G']['project_phase'] = 'working_phase_4'
        paths['G'] = ('g', 'Phase 4 completion estimate: 100%')
        self.assertEqual(hierarchy_project_progress('P', projects, paths), (99, True))

    def test_working_project_progress_weights_phases_and_handles_missing_estimates(self):
        from portfolio_manager.workspace_window import overall_project_progress
        for phase, estimate, expected in ((1, 40, 10), (2, 50, 38), (3, 80, 70), (4, 100, 99)):
            meta = {'workflow_version': 3, 'project_phase': f'working_phase_{phase}'}
            body = f'Phase {phase} completion estimate: 10% (best guess)\nPhase {phase} completion estimate: {estimate}% (best guess)'
            with self.subTest(phase=phase):
                self.assertEqual(overall_project_progress(meta, body), (expected, True))
                self.assertEqual(overall_project_progress(meta, ''), ((phase - 1) * 25, False))
        self.assertEqual(overall_project_progress({'workflow_version': 3, 'project_phase': 'complete'}, ''), (100, True))
        self.assertEqual(overall_project_progress({'workflow_version': 3, 'project_phase': 'working_phase_4'},
                                                  'Phase 4 completion estimate: 100%'), (99, True))
        migrated = {'workflow_version': 3, 'project_phase': 'working_phase_2', 'workflow_v3_migration': { 'old': 2 }}
        self.assertEqual(overall_project_progress(migrated, 'Phase 2 completion estimate: 90%\n## Four-phase workflow migration\nNo new estimate.'), (25, False))
        self.assertEqual(overall_project_progress(migrated, 'Phase 2 completion estimate: 90%\n## Four-phase workflow migration\nPhase 2 completion estimate: 20%'), (30, True))

    def test_all_phase_prompts_require_estimate_in_project_record(self):
        from portfolio_manager.workspace_window import PROMPTS
        root = Path(__file__).resolve().parents[2]
        for option, (_, filename, _) in PROMPTS.items():
            phase = '1' if option in ('research', 'idea', 'recheck') else option[-1]
            with self.subTest(option=option):
                prompt = (root / filename).read_text(encoding='utf-8')
                self.assertIn(f'Phase {phase} completion estimate: N% (best guess)', prompt)
                self.assertIn('project', prompt)

    def test_working_project_toggle_syncs_between_windows(self):
        from portfolio_manager.workspace_window import WorkspaceWindow
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            project = _record(repo, 'DEMO-092').relative_to(repo).as_posix()
            host = ManagerHost(repo, root / 'state')
            windows = []
            try:
                for client in ('a' * 32, 'b' * 32):
                    window = WorkspaceWindow(host, host.workspace(client, {'path': project}),
                                             on_emergency=lambda:None, on_stop_all=lambda:None,
                                             on_access=lambda:None, on_close=lambda _:None)
                    window._entry_future.result(timeout=10)
                    window.sync()
                    windows.append(window)
                windows[0].project_working.setChecked(True)
                windows[1].sync()
                self.assertTrue(windows[1].project_working.isChecked())
                self.assertEqual(windows[1].working_projects_list.count(), 1)
                windows[1].project_working.setChecked(False)
                windows[0].sync()
                self.assertFalse(windows[0].project_working.isChecked())
                self.assertTrue(windows[0].select('business_portfolio/niches'))
                self.assertEqual(windows[0].working_projects_list.count(), 0)
            finally:
                for window in windows:
                    window.close()
                    window._pool.shutdown(wait=True, cancel_futures=True)
                host.close()

    def test_business_niches_show_order_and_counts(self):
        repo=Path(__file__).resolve().parents[2]
        rows=niche_entries(repo)
        from business_portfolio.tools.build_browser import load_portfolio
        metadata = load_portfolio(repo / 'business_portfolio')['niches']
        self.assertEqual({row[4] for row in rows}, {node['id'] for node in metadata})
        roots = [row for row in rows if row[0].count('/') == 2]
        self.assertEqual(len(roots), sum(node['parent'] is None for node in metadata))
        self.assertEqual([row[3] for row in roots], sorted(row[3] for row in roots))
        # Derive expected totals from canonical project records, not a hardcoded
        # count. Phase 1 can add project folders without changing this test.
        expected_counts = []
        for row in roots:
            category = repo / row[0]
            paths = list(category.glob('**/project.md'))
            paths += list(category.glob('**/projects/*.md'))
            expected_counts.append(sum(
                path.is_file() and 'work' not in path.relative_to(category).parts
                for path in paths
            ))
        self.assertEqual([row[2] for row in roots],expected_counts)
        entries = dict(project_entries(repo))
        self.assertTrue(all(entries.get(row[0]) for row in rows))

    def test_slow_milestone_refresh_does_not_block_navigation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-020')
            window = self._open_window(repo, root / 'state')
            release, started = threading.Event(), threading.Event()
            try:
                if window._milestone_future:
                    window._milestone_future.result(timeout=5)
                    window._refresh_milestone_progress()
                window._milestone_future = None
                window._next_milestone_check = 0
                def slow_snapshot():
                    started.set()
                    release.wait(5)
                    return {'projects': []}
                with patch.object(window.host.coordinator, 'snapshot', side_effect=slow_snapshot):
                    window._refresh_milestone_progress()
                    self.assertTrue(started.wait(1))
                    result = window._pool.submit(lambda: 'navigation available')
                    self.assertEqual(result.result(timeout=1), 'navigation available')
            finally:
                release.set()
                window._test_close()

    def test_slow_navigation_scan_does_not_block_expanding_tree(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);repo=root/'repo';_record(repo,'DEMO-020')
            host=ManagerHost(repo,root/'state');window=None
            release=threading.Event();started=threading.Event()
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow
                window=WorkspaceWindow(host,host.workspace('b'*32,{}),on_emergency=lambda:None,
                                       on_stop_all=lambda:None,on_access=lambda _:None,on_close=lambda _:None)
                window._entry_future.result(timeout=5);window.sync()
                if window._signature_future:
                    window._signature_future.result(timeout=5);window.sync()
                window._signature_future=None;window._next_signature_check=0
                def slow_scan(repo):
                    started.set();release.wait(5);return ()
                with patch.object(window,'_current_working_signature',side_effect=slow_scan):
                    before=perf_counter();window.sync()
                    self.assertLess(perf_counter()-before,1)
                    self.assertTrue(started.wait(1))
                    item=window.tree.topLevelItem(0)
                    item.setExpanded(False);item.setExpanded(True)
                    before=perf_counter();window.sync()
                    self.assertLess(perf_counter()-before,1)
                    self.assertTrue(item.isExpanded())
            finally:
                release.set()
                if window:window.close()
                host.close()

    def test_niche_count_skips_project_work_directories(self):
        with TemporaryDirectory() as temp:
            repo=Path(temp)/'repo';_record(repo,'DEMO-021')
            work=repo/'business_portfolio/niches/demo/projects/example/work'
            work.mkdir(parents=True)
            (work/'NICHE.json').write_text('not portfolio metadata',encoding='utf-8')
            original=os.walk
            visited=[]
            def tracked(*args,**kwargs):
                for folder, dirs, files in original(*args,**kwargs):
                    visited.append(Path(folder))
                    yield folder, dirs, files
            with patch('portfolio_manager.workspace_window.os.walk', side_effect=tracked):
                rows=niche_entries(repo)
            self.assertEqual(rows[0][2],1)
            self.assertNotIn(work,visited)

    def test_closed_window_is_released_without_waiting_for_cyclic_gc(self):
        import weakref
        from PySide6.QtCore import QCoreApplication, QEvent
        from portfolio_manager.workspace_window import WorkspaceWindow
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'; _record(repo, 'DEMO-023')
            host = ManagerHost(repo, root / 'state')
            window = None
            try:
                window = WorkspaceWindow(host, host.workspace('d' * 32, {}),
                                         on_emergency=lambda: None, on_stop_all=lambda: None,
                                         on_access=lambda: None, on_close=lambda _: None)
                window._entry_future.result(timeout=5); window.sync()
                # Recursive visitor closures used to retain the entire Qt window
                # until GC, which may run on a filesystem worker thread.
                for _ in range(5):
                    window._refresh_working_rows()
                    window._refresh_project_phase_rows()
                reference = weakref.ref(window)
                window.close()
                window._pool.shutdown(wait=True, cancel_futures=True)
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()
                window = None
                self.assertIsNone(reference())
            finally:
                if window is not None:
                    window.close()
                host.close()

    def test_slow_folder_preview_does_not_block_or_replace_new_selection(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);repo=root/'repo';_record(repo,'DEMO-022')
            (repo/'sample.txt').write_text('new selection',encoding='utf-8')
            host=ManagerHost(repo,root/'state');window=None
            release=threading.Event();started=threading.Event()
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow, folder_preview
                window=WorkspaceWindow(host,host.workspace('c'*32,{}),on_emergency=lambda:None,
                                       on_stop_all=lambda:None,on_access=lambda _:None,on_close=lambda _:None)
                window._entry_future.result(timeout=5);window.sync()
                if window._preview_future:
                    window._preview_future[1].result(timeout=5);window.sync()
                def slow_preview(repo, selection):
                    started.set();release.wait(5);return folder_preview(repo, selection)
                with patch('portfolio_manager.workspace_window.folder_preview', side_effect=slow_preview):
                    before=perf_counter()
                    self.assertTrue(window.select('business_portfolio/niches/demo'))
                    self.assertLess(perf_counter()-before,1)
                    self.assertTrue(started.wait(1))
                    self.assertTrue(window.select('sample.txt'))
                    self.assertEqual(window.preview.toPlainText(),'new selection')
                    release.set();window.sync()
                    self.assertEqual(window.preview.toPlainText(),'new selection')
            finally:
                release.set()
                if window:window.close()
                host.close()

    @staticmethod
    def _copy_templates(repo):
        from portfolio_manager.workspace_window import PROMPTS
        source = Path(__file__).resolve().parents[2]
        for _, filename, _ in PROMPTS.values():
            (repo / filename).write_bytes((source / filename).read_bytes())
        template = repo / 'business_portfolio/tools/browser_template.html'
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_bytes((source / 'business_portfolio/tools/browser_template.html').read_bytes())

    def test_franchise_tasks_are_first_class_filtered_records(self):
        from portfolio_manager.workspace_window import ROLE
        from portfolio_manager.record_folders import record_folder
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-088')
            window = self._open_window(repo, root / 'state')
            account = window.host.income_accounts.create('N-demo', 'Task franchise')
            tasks = window.host.franchise_tasks
            report = json.dumps(dict(report='Verified', tasks=[
                dict(title='Later', description='Later task', acceptance=['Check later'],
                     outputs=['deliverables/later.md'], deadline_days=3, delivery='local'),
                dict(title='Earlier', description='Earlier task', acceptance=['Check earlier'],
                     outputs=['deliverables/earlier.md'], deadline_days=1, delivery='local')]))
            later, earlier = tasks.import_report(account, 'test', report, 21)
            window._next_account_check = 0
            window.sync()
            for key, control in window.visibility_filters.items():
                control.setChecked(key == 'task')
            selection = 'franchise-task:' + earlier
            self.assertTrue(window.select(selection))
            item = window.tree.currentItem()
            self.assertEqual(item.data(0, ROLE), selection)
            self.assertFalse(item.isHidden())
            self.assertFalse(item.parent().isHidden())
            self.assertEqual(item.parent().child(0).data(0, ROLE), selection)
            tabs = [window.detail_tabs.tabText(i) for i in range(window.detail_tabs.count())
                    if window.detail_tabs.isTabVisible(i)]
            self.assertEqual(tabs, ['Progress', 'Overview', 'Work', 'Create'])
            self.assertFalse(window.creation_panel.tabs.isTabVisible(1))
            self.assertIn('Check earlier', window.task_overview.toPlainText())
            self.assertEqual(window.task_panel.task['id'], earlier)
            self.assertEqual(record_folder(window.host, selection), tasks.folder(account, earlier))
            self.assertEqual([r[1] for r in window._working_rows(set())], [earlier])
            window._activity_at = 0
            window._refresh_tree_activity()
            self.assertEqual(item.data(3, ROLE), 'queued')

    def test_verified_proposal_activity_survives_navigation(self):
        from portfolio_manager.activity_state import activity_snapshot
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-087')
            window = self._open_window(repo, root / 'state')
            scope = 'business_portfolio/niches/demo'
            with window.host.coordinator._database(write=True) as db:
                db.execute("""INSERT INTO portfolio_research(id,scope,request,status,stage,detail,updated_at)
                    VALUES (?,?,?,'awaiting approval','approval','Proposal ready','2026-12-10')""",
                    ('a'*32, scope, '{}'))
            self.assertEqual(activity_snapshot(window.host)[scope], 'proposal')
            self.assertTrue(window.select(scope))
            window._activity_at = 0
            window._refresh_tree_activity()
            item = window.tree.currentItem()
            self.assertEqual(item.data(3, ROLE), 'proposal')
            window._refresh_tree_activity()
            self.assertIs(window.tree.currentItem(), item)

    def _open_window(self, repo, state):
        from portfolio_manager.workspace_window import WorkspaceWindow
        host = ManagerHost(repo, state)
        window = WorkspaceWindow(host, host.workspace('a' * 32, {}),
                                 on_emergency=lambda: None, on_stop_all=lambda: None,
                                 on_access=lambda: None, on_close=lambda _: None,
                                 on_resume=lambda: None)
        closed = []
        def close():
            if not closed:
                closed.append(True)
                del window._test_close
                window.close()
                window._pool.shutdown(wait=True, cancel_futures=True)
                from PySide6.QtCore import QCoreApplication, QEvent
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()
                host.close()
        window._test_close = close
        self.addCleanup(close)
        window._entry_future.result(timeout=10)
        window.sync()
        return window

    def _paste_dialog(self, window, text):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialogButtonBox, QLabel, QPlainTextEdit
        failures = []
        def fill():
            dialog = self.app.activeModalWidget()
            try:
                dialog.findChild(QPlainTextEdit).setPlainText(text)
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                if dialog.isVisible():
                    failures.append(dialog.findChildren(QLabel)[-1].text() or 'The pasted text was rejected.')
                    dialog.reject()
            except Exception as error:
                failures.append(str(error))
                if dialog:
                    dialog.reject()
        QTimer.singleShot(0, fill)
        window._paste_project()
        self.assertEqual(failures, [])


    def test_new_project_remains_responsive_while_browser_rebuild_is_slow(self):
        from time import perf_counter
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'DEMO-060')
            self._copy_templates(repo)
            from portfolio_manager.project_management import create_niche
            child = create_niche(repo, 'business_portfolio/niches/demo', 'Work')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(child['path']))
            from portfolio_manager.project_management import build_browser
            original_build = build_browser.build
            started = threading.Event()
            release = threading.Event()
            def slow_build(portfolio):
                started.set()
                if not release.wait(8):
                    raise ValueError('simulated stalled rebuild')
                return original_build(portfolio)
            try:
                with patch('portfolio_manager.project_management.build_browser.build',
                           side_effect=slow_build):
                    start = perf_counter()
                    window.new_project.click()
                    self.assertLess(perf_counter() - start, 0.6)
                    self.assertFalse(window.new_project.isEnabled())
                    self.assertTrue(started.wait(3))
                    # Can still process events, select another folder, and use the UI.
                    start = perf_counter()
                    self.app.processEvents()
                    self.assertTrue(window.select('business_portfolio'))
                    self.assertLess(perf_counter() - start, 1.0)
                    release.set()
                    future = window._project_creation[1]
                    result = future.result(timeout=15)
                    window.sync()
                    self.assertTrue(window.new_project.isEnabled())
                    # Finishing an async create must not override newer selection.
                    self.assertEqual(window.workspace_state['selection'], 'business_portfolio')
                    self.assertTrue((repo / result['path']).is_file())
            finally:
                release.set()
            window._test_close()

    def test_empty_project_creation_two_prompts_and_one_verified_paste(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'DEMO-011')
            self._copy_templates(repo)
            from portfolio_manager.project_management import create_niche
            child = create_niche(repo, 'business_portfolio/niches/demo', 'Work')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.research_tools.isHidden())
            self.assertTrue(window.select(child['path']))
            self.assertFalse(window.niche_tools.isHidden())
            self.assertTrue(window.research_tools.isHidden())
            self.assertEqual(window.prompt_menu.actions(), [])
            window.new_project.click()
            self.assertFalse(window.new_project.isEnabled())
            window._project_creation[1].result(timeout=15)
            window.sync()
            selection = window.workspace_state['selection']
            self.assertNotIn('/projects/', selection)
            from business_portfolio.tools.build_browser import parse_project
            from portfolio_manager.project_update import snapshot_sha256
            path = repo / selection
            meta, body = parse_project(path.read_text(encoding='utf-8'))
            self.assertEqual((meta['title'], meta['project_phase']), ('Empty project', 'working_phase_1'))
            self.assertEqual(window.copy_prompt.text(), 'Copy research prompt')
            self.assertFalse(window.paste_project.isHidden())
            window.research_budget.setText('50.25')
            self.assertEqual(window.project_days.text(), '21')
            window.project_days.setText('10')
            window._copy_megaprompt('research')
            copied = self.app.clipboard().text()
            template = copied.split('## Complete current project record')[0]
            self.assertIn('TOTAL_PROJECT_WINDOW: Up to 10 calendar days', template)
            self.assertNotIn('2–21', template)
            self.assertNotIn('3 weeks', template)
            self.assertIn('"maximum": 10', template)
            self.assertIn(path.read_text(encoding='utf-8'), copied)
            self.assertIn('BASE_SHA256: ' + snapshot_sha256(path.read_text(encoding='utf-8')), copied)
            self.assertIn('BUSINESS_NICHE: Work', copied)
            self.assertIn('BUDGET_CEILING_CAD: 50.25', copied)
            self.assertFalse(copied.startswith('/goal'))
            with patch.object(window, '_ask_idea', return_value=('A useful pathfinding system', True)):
                window._copy_megaprompt('idea')
            self.assertIn('PROJECT_IDEA:\nA useful pathfinding system', self.app.clipboard().text())
            window._copy_megaprompt('recheck')
            self.assertIn('Good to go', self.app.clipboard().text())
            # An empty record cannot advance from the phase control.
            self.assertFalse(window.phase_apply.isEnabled())
            window.phase_apply.click()
            self.assertEqual(parse_project(path.read_text(encoding='utf-8'))[0]['project_phase'], 'working_phase_1')
            self.assertEqual(len(window.prompt_menu.actions()), 3)
            self.assertIn('Phase 1b', self.app.clipboard().text())
            from portfolio_manager.tests.test_project_update import VERIFIED_BODY, verified_fields
            meta.update(title='Useful Pathfinding', record_type='software_product', draft=False,
                        delivery_window_days={'minimum': 2, 'maximum': 10},
                        project_update_base_sha256=snapshot_sha256(path.read_text(encoding='utf-8')),
                        **verified_fields())
            research = '---\n' + json.dumps(meta) + '\n---\n' + VERIFIED_BODY
            self._paste_dialog(window,  '```markdown\n' + research + '\n```')
            updated, _ = parse_project(path.read_text(encoding='utf-8'))
            self.assertEqual(updated['project_phase'], 'working_phase_2')
            self.assertEqual(updated['title'], 'Useful Pathfinding')
            self.assertEqual(updated['workflow_version'], 3)
            self.assertEqual(updated['phase_history'][-1]['from'], 'working_phase_1')
            self.assertEqual(updated['phase_history'][-1]['to'], 'working_phase_2')
            self.assertNotIn('project_update_phase_1b', updated)
            self.assertEqual(window.copy_prompt.text(), 'Copy build prompt')
            self.assertFalse(window.research_budget.isHidden())
            self.assertFalse(window.budget_label.isHidden())
            window._copy_megaprompt('phase2')
            self.assertTrue(self.app.clipboard().text().startswith('/goal '))
            self.assertIn('Total project day limit across all four phases: 10 calendar days', self.app.clipboard().text())
            self.assertIn('Planning budget ceiling (CAD): 50.25', self.app.clipboard().text())
            self.assertIn('pass this project ID or canonical project path to portfolio_open', self.app.clipboard().text())
            window.project_days.setText('0')
            before = self.app.clipboard().text()
            window._copy_megaprompt('phase2')
            self.assertEqual(self.app.clipboard().text(), before)
            self.assertTrue(window.paste_project.isHidden())
            self.assertTrue(window.phase_apply.isEnabled())
            self.assertEqual(window.phase_apply.text(), 'Manually advance to Phase 3')
            window._test_close()
            reopened = self._open_window(repo, root / 'state2')
            self.assertEqual(reopened.project_days.text(), '10')
            self.assertEqual(reopened.research_budget.text(), '50.25')
            reopened._test_close()

    def test_investment_prompt_and_phase_controls_use_adaptive_labels(self):
        from business_portfolio.tools.build_browser import parse_project
        from portfolio_manager.project_management import create_project
        from portfolio_manager.project_update import snapshot_sha256, replace_project_text
        from business_portfolio.tools.income_models import research_sections
        from portfolio_manager.tests.test_project_update import verified_fields
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'DEMO-085')
            self._copy_templates(repo)
            folder = repo / 'business_portfolio/niches/investing'
            folder.mkdir()
            (folder / 'NICHE.json').write_text(json.dumps(dict(
                id='N-test-investing', title='Investing', parent=None, path='investing',
                priority=1, working=True)), encoding='utf-8')
            project = create_project(repo, folder.relative_to(repo).as_posix())
            path = repo / project['path']
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(project['path']))
            window._copy_megaprompt('research')
            copied = self.app.clipboard().text()
            self.assertIn('INCOME_MODEL: investment', copied)
            self.assertIn('### Stage 1 — Opportunity research', copied)
            self.assertIn('Research an income opportunity', window.prompt_menu.actions()[0].text())
            raw = path.read_text(encoding='utf-8')
            meta, _ = parse_project(raw)
            body = '# Fictional fund research\n\n' + '\n\n'.join(
                h + '\n\nFictional check: https://example.org/evidence' for h in research_sections(meta))
            meta.update(title='Fictional fund', record_type='income_opportunity', draft=False,
                        project_update_base_sha256=snapshot_sha256(raw), **verified_fields())
            replace_project_text(repo, project['path'], '---\n' + json.dumps(meta) + '\n---\n' + body)
            window._refresh_prompt_menu(project['path'])
            window._preview(project['path'])
            self.assertEqual(window.copy_prompt.text(), 'Copy preparation prompt')
            window._copy_megaprompt('phase2')
            self.assertIn('INCOME_MODEL: investment', self.app.clipboard().text())
            self.assertIn('Preparation & verification', window.phase_selector.currentText())
            window._test_close()

    def test_idea_dialog_wraps_long_text_and_preserves_input(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QTextOption
        from PySide6.QtWidgets import QPlainTextEdit
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'; _record(repo, 'DEMO-084')
            window = self._open_window(repo, root / 'state')
            idea = 'A long product idea ' * 60 + '\n' + 'unbrokenword' * 50
            observed = {}
            def fill_and_accept():
                dialog = self.app.activeModalWidget()
                editor = dialog.findChild(QPlainTextEdit)
                editor.setPlainText(idea)
                self.app.processEvents()
                observed['wrap'] = editor.lineWrapMode()
                observed['word_wrap'] = editor.wordWrapMode()
                observed['horizontal_max'] = editor.horizontalScrollBar().maximum()
                dialog.accept()
            QTimer.singleShot(0, fill_and_accept)
            self.assertEqual(window._ask_idea(), (idea, True))
            self.assertEqual(observed['wrap'], QPlainTextEdit.LineWrapMode.WidgetWidth)
            self.assertEqual(observed['word_wrap'], QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            self.assertEqual(observed['horizontal_max'], 0)
            QTimer.singleShot(0, lambda: self.app.activeModalWidget().reject())
            self.assertFalse(window._ask_idea()[1])
            window._test_close()

    def test_day_limit_updates_every_prompt_template(self):
        from portfolio_manager.workspace_window import PROMPTS, configure_project_day_limit
        repo = Path(__file__).resolve().parents[2]
        for _, filename, _ in PROMPTS.values():
            with self.subTest(filename=filename):
                source = (repo / filename).read_text(encoding='utf-8')
                updated = configure_project_day_limit(source, 10)
                self.assertNotIn('2–21', updated)
                self.assertNotIn('3 weeks', updated)
                self.assertNotIn('three weeks', updated)
                self.assertNotIn('"maximum": 21', updated)
                self.assertEqual((repo / filename).read_text(encoding='utf-8'), source)

    def test_window_label_follows_project_and_preserves_full_chat_identifier(self):
        from business_portfolio.tools.build_browser import parse_project
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            first = _record(repo, 'DEMO-080')
            second = _record(repo, 'DEMO-081')
            window = self._open_window(repo, root / 'state')
            fallback = 'Chat ' + window.workspace_id
            self.assertEqual(window.chat_label.text(), fallback)
            self.assertEqual(window.windowTitle(), 'Portfolio Manager | ' + fallback)
            self.assertTrue(window.select(first.relative_to(repo).as_posix()))
            self.assertEqual(window.chat_label.text(), 'Fictional DEMO-080')
            self.assertEqual(window.windowTitle(), 'Portfolio Manager | Fictional DEMO-080')
            self.assertTrue(window.select(second.relative_to(repo).as_posix()))
            self.assertEqual(window.chat_label.text(), 'Fictional DEMO-081')
            raw = second.read_text(encoding='utf-8')
            meta, body = parse_project(raw)
            meta['title'] = 'Renamed project'
            second.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            window.sync()
            self.assertEqual(window.chat_label.text(), 'Renamed project')
            self.assertTrue(window.select('business_portfolio/niches/demo'))
            self.assertEqual(window.chat_label.text(), fallback)
            window._test_close()

    def test_project_selected_before_open_names_workspace(self):
        from portfolio_manager.workspace_window import WorkspaceWindow
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            project = _record(repo, 'DEMO-082').relative_to(repo).as_posix()
            host = ManagerHost(repo, root / 'state')
            window = None
            try:
                workspace = host.workspace('c' * 32, {'project_id': 'DEMO-082'})
                self.assertEqual(workspace['selection'], project)
                window = WorkspaceWindow(host, workspace, on_emergency=lambda:None,
                                         on_stop_all=lambda:None, on_access=lambda:None,
                                         on_close=lambda _:None)
                self.assertEqual(window.chat_label.text(), 'Fictional DEMO-082')
                window._entry_future.result(timeout=10)
                window.sync()
                self.assertEqual(window.tree.currentItem().data(0, ROLE), project)
                item = window.tree.currentItem()
                while item.parent():
                    self.assertTrue(item.parent().isExpanded())
                    item = item.parent()
            finally:
                if window:
                    window.close()
                    window._pool.shutdown(wait=True, cancel_futures=True)
                host.close()

    @unittest.skipUnless(Dashboard, 'Windows-only Computer Bridge integration')
    def test_reopening_project_window_reveals_selection_from_other_view(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            project = _record(repo, 'DEMO-083').relative_to(repo).as_posix()
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(project))
            window._change_view('completed')
            dashboard = SimpleNamespace(workspace_windows={window.workspace_id: window})
            Dashboard.show_workspace(dashboard, window.workspace_state)
            self.assertEqual(window._tree_mode, 'projects')
            self.assertEqual(window.tree.currentItem().data(0, ROLE), project)
            self.assertEqual(window.workspace_state['selection'], project)
            item = window.tree.currentItem()
            while item.parent():
                self.assertTrue(item.parent().isExpanded())
                item = item.parent()
            window._test_close()

    def test_execution_prompt_handoffs_and_full_record_progress(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            legacy = _record(repo, 'DEMO-012')
            folder = legacy.parent.parent / 'demo-012'
            (folder / 'work').mkdir(parents=True)
            path = folder / 'project.md'
            from business_portfolio.tools.build_browser import parse_project
            meta, body = parse_project(legacy.read_text())
            meta.update(workflow_version=2, project_phase='working_phase_4')
            path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body +
                            '\n' + 'Preserved research. ' * 8000 +
                            '\nPhase 4 completion estimate: 37% (best guess)\n')
            legacy.unlink()
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            selection = path.relative_to(repo).as_posix()
            self.assertTrue(window.select(selection))
            window.research_budget.setText('75.50')
            window.project_days.setText('12')
            self.assertIn('37%', window.project_tasks.toPlainText())
            self.assertIn('37%', window.project_record.toPlainText())
            from portfolio_manager.project_lifecycle import set_phase, read_completions
            for number, label in ((2, 'build'), (3, 'release'), (4, 'marketing')):
                window._preview(selection)
                self.assertEqual(window.copy_prompt.text(), f'Copy {label} prompt')
                self.assertEqual(len(window.prompt_menu.actions()), 1)
                self.assertFalse(window.research_budget.isHidden())
                self.assertFalse(window.budget_label.isHidden())
                self.assertFalse(window.project_days.isHidden())
                self.assertTrue(window.paste_project.isHidden())
                window._copy_megaprompt(f'phase{number}')
                self.assertTrue(self.app.clipboard().text().startswith('/goal '))
                self.assertIn(selection, self.app.clipboard().text())
                self.assertIn('Planning budget ceiling (CAD): 75.50', self.app.clipboard().text())
                self.assertIn('Total project day limit across all four phases: 12 calendar days.', self.app.clipboard().text())
                self.assertIn('this planning ceiling does not authorize spending', self.app.clipboard().text())
                self.assertIn(f'Phase {number} completion estimate:', self.app.clipboard().text())
                if number < 4:
                    set_phase(repo, selection, f'working_phase_{number+1}', actor='codex',
                              evidence=f'Fictional Phase {number} completed evidence.')
            receipt = set_phase(repo, selection, 'complete', actor='codex', evidence='All marketing checked.',
                                description='Fictional end-to-end completed product.',
                                sale_urls=['https://example.org/shop'], marketing_urls=['https://example.org/post'])
            window._preview(selection)
            self.assertTrue(window.research_tools.isHidden())
            self.assertEqual(len(read_completions(repo)), 1)
            self.assertTrue(Path(receipt['snapshot']).is_file())
            window._test_close()

    def test_manual_execution_phase_fallback_requires_confirmation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            from portfolio_manager.project_management import create_project
            _record(repo, 'DEMO-055')
            self._copy_templates(repo)
            created = create_project(repo, 'business_portfolio/niches/demo', 'Fictional Product')
            path = repo / created['path']
            from business_portfolio.tools.build_browser import parse_project
            from portfolio_manager.project_lifecycle import set_phase, read_completions
            from PySide6.QtWidgets import QMessageBox
            meta, body = parse_project(path.read_text(encoding='utf-8'))
            meta.update(draft=False, record_type='software_product', project_phase='working_phase_2')
            path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(created['path']))
            self.assertTrue(window.phase_apply.isEnabled())
            self.assertEqual(window.phase_apply.text(), 'Manually advance to Phase 3')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
                window.phase_apply.click()
            self.assertEqual(parse_project(path.read_text(encoding='utf-8'))[0]['project_phase'], 'working_phase_2')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                window.phase_apply.click()
            meta, _ = parse_project(path.read_text(encoding='utf-8'))
            self.assertEqual(meta['project_phase'], 'working_phase_3')
            self.assertIn('NOT VERIFIED', meta['phase_history'][-1]['evidence'])
            self.assertEqual(window.phase_apply.text(), 'Manually advance to Phase 4')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                window.phase_apply.click()
            self.assertEqual(parse_project(path.read_text(encoding='utf-8'))[0]['project_phase'], 'working_phase_4')
            self.assertFalse(window.phase_apply.isEnabled())
            self.assertFalse(read_completions(repo))
            window._test_close()

    def test_delete_project_button_only_removes_selected_project(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            from portfolio_manager.project_management import create_project
            _record(repo, 'DEMO-056')
            self._copy_templates(repo)
            created = create_project(repo, 'business_portfolio/niches/demo')
            record = repo / created['path']
            (record.parent / 'work/asset.txt').write_text('preserved asset')
            window = self._open_window(repo, root / 'state')
            self.assertTrue(window.select(created['path']))
            self.assertFalse(window.delete_project.isHidden())
            from PySide6.QtWidgets import QMessageBox
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
                window.delete_project.click()
            self.assertTrue(record.is_file())
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                window.delete_project.click()
            window._project_deletion[2].result(timeout=15)
            window.sync()
            self.assertFalse(record.exists())
            self.assertEqual(window.workspace_state['selection'], 'business_portfolio/niches/demo')
            backup = repo / 'business_portfolio/.local/deleted_projects'
            self.assertEqual(len(list(backup.rglob('project.md'))), 1)
            self.assertEqual(next(backup.rglob('asset.txt')).read_text(), 'preserved asset')
            self.assertTrue((repo / 'business_portfolio/niches/demo/NICHE.json').is_file())
            window._test_close()

    def test_slow_project_deletion_keeps_window_responsive_and_preserves_new_selection(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            from portfolio_manager.project_management import create_project, delete_project
            _record(repo, 'DEMO-057'); self._copy_templates(repo)
            created = create_project(repo, 'business_portfolio/niches/demo')
            window = self._open_window(repo, root / 'state')
            started = threading.Event(); release = threading.Event()
            def slow_delete(*args, **kwargs):
                started.set()
                if not release.wait(10):
                    raise RuntimeError('Test did not release deletion')
                return delete_project(*args, **kwargs)
            try:
                self.assertTrue(window.select(created['path']))
                from PySide6.QtWidgets import QMessageBox
                with patch('portfolio_manager.project_management.delete_project', side_effect=slow_delete) as call:
                    with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                        before = perf_counter(); window.delete_project.click()
                        self.assertLess(perf_counter() - before, 1)
                    self.assertTrue(started.wait(2))
                    self.assertFalse(window.delete_project.isEnabled())
                    window._delete_project()
                    self.assertEqual(call.call_count, 1)
                    self.assertTrue(window.select('business_portfolio/niches/demo'))
                    before = perf_counter(); window.sync()
                    self.assertLess(perf_counter() - before, 1)
                    release.set()
                    window._project_deletion[2].result(timeout=15)
                    window.sync()
                    self.assertEqual(window.workspace_state['selection'], 'business_portfolio/niches/demo')
                    self.assertFalse((repo / created['path']).exists())
                    self.assertTrue(window.delete_project.isEnabled())
            finally:
                release.set()
                if window._project_deletion:
                    window._project_deletion[2].result(timeout=15); window.sync()
                window._test_close()

    def test_niche_buttons_create_child_and_delete_recoverably(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            _record(repo, 'DEMO-040')
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            parent = 'business_portfolio/niches/demo'
            window.select(parent)
            from PySide6.QtWidgets import QInputDialog, QMessageBox
            self.assertTrue(window.new_niche.isHidden())
            self.assertTrue(window.new_project.isHidden())
            self.assertTrue(window.new_account.isHidden())
            from portfolio_manager.project_management import create_niche
            child = create_niche(repo, parent, 'Work')['path']
            window._refresh_after_edit(child)
            window._entry_future.result(timeout=10)
            window.sync()
            window.select(child)
            self.assertEqual(child, parent + '/work')
            self.assertTrue((repo / child / 'NICHE.json').is_file())
            window.new_project.click()
            window._project_creation[1].result(timeout=15)
            window.sync()
            project = repo / window.workspace_state['selection']
            self.assertTrue(project.is_file())
            window._entry_future.result(timeout=10); window.sync()
            self.assertIn(child, [row[0] for row in window._niche_entries])
            window.select(child)
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
                window.delete_niche.click()
            self.assertTrue(project.is_file())
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                window.delete_niche.click()
            self.assertFalse((repo / child).exists(), window.notice.text())
            self.assertEqual(window.workspace_state['selection'], parent)
            recovery = repo / 'business_portfolio/.local/deleted_niches'
            self.assertEqual(len(list(recovery.rglob('project.md'))), 1)
            self.assertTrue(window.research_tools.isHidden())
            window._test_close()

    def test_drop_update_on_research_detail_preserves_phase_and_work(self):
        with TemporaryDirectory() as temp:
            root = Path(temp); repo = root / 'repo'
            legacy = _record(repo, 'DEMO-030')
            folder = legacy.parent.parent / 'demo-030'
            (folder / 'work').mkdir(parents=True)
            path = folder / 'project.md'
            from business_portfolio.tools.build_browser import parse_project
            meta, body = parse_project(legacy.read_text())
            meta.update(workflow_version=2, project_phase='working_phase_3')
            path.write_text('---\n' + json.dumps(meta) + '\n---\n' + body, encoding='utf-8')
            legacy.unlink()
            owned = folder / 'work/keep.txt'; owned.write_text('owned work')
            self._copy_templates(repo)
            window = self._open_window(repo, root / 'state')
            window.show()
            selection = path.relative_to(repo).as_posix()
            window.select(selection)
            window.project_tabs.setCurrentWidget(window.project_record)
            self.app.processEvents()
            from portfolio_manager.project_update import snapshot_sha256
            meta['project_update_base_sha256'] = snapshot_sha256(path.read_text(encoding='utf-8'))
            update = root / 'updated.md'
            update.write_text('---\n' + json.dumps(meta) + '\n---\n# Revised marketing plan\n'
                              'Specific audiences, appropriate channels and measured initial actions. '
                              'https://example.org/marketing-policy\n')
            from PySide6.QtCore import QPoint, QPointF, QMimeData, QUrl
            from PySide6.QtGui import QDragEnterEvent, QDropEvent
            mime = QMimeData(); mime.setUrls([QUrl.fromLocalFile(str(update))])
            enter = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime,
                                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            target = window.project_record.viewport()
            self.app.sendEvent(target, enter)
            self.assertTrue(enter.isAccepted())
            drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                              Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            self.app.sendEvent(target, drop)
            self.assertTrue(drop.isAccepted(), window.notice.text())
            self.assertEqual(parse_project(path.read_text(encoding='utf-8'))[0]['project_phase'], 'working_phase_1')
            self.assertIn('Revised marketing plan', window.project_record.toPlainText())
            self.assertEqual(owned.read_text(), 'owned work')
            self.assertEqual(window.copy_prompt.text(), 'Copy research prompt')
            window._test_close()

    def test_working_toggles_persist_and_sync_between_windows(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);repo=root/'repo';_record(repo,'DEMO-010')
            parent=repo/'business_portfolio/niches/demo/NICHE.json'
            meta=json.loads(parent.read_text());meta.update(priority=1,working=False);parent.write_text(json.dumps(meta))
            child=repo/'business_portfolio/niches/demo/child';child.mkdir()
            childfile=child/'NICHE.json'
            childfile.write_text(json.dumps({'id':'N-child','title':'Child','parent':'N-demo','path':'demo/child','priority':1,'working':False}))
            host=ManagerHost(repo,root/'state');windows=[]
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow
                for client in ('1'*32,'2'*32):
                    window=WorkspaceWindow(host,host.workspace(client,{}),on_emergency=lambda:None,
                                           on_stop_all=lambda:None,on_access=lambda:None,on_close=lambda _:None)
                    windows.append(window)
                first,second=windows
                def find_item(window,ident):
                    def walk(item):
                        if item.data(0,NICHE_ID_ROLE)==ident:return item
                        for i in range(item.childCount()):
                            found=walk(item.child(i))
                            if found:return found
                    return walk(window.tree.topLevelItem(0))
                deadline=perf_counter()+4
                while (not first._entries_ready or not second._entries_ready) and perf_counter()<deadline:
                    first.sync();second.sync();self.app.processEvents()
                for window in (first, second):
                    window._tree_mode = 'niches'
                    window._root_node()
                self.assertEqual(first._drop_niche_from_item(find_item(first,'N-child')),
                                 'business_portfolio/niches/demo/child')
                self.assertIsNone(first._drop_niche_from_item(first.tree.topLevelItem(0)))
                find_item(first,'N-child').setCheckState(0,Qt.CheckState.Checked)
                with patch.object(first, '_load_navigation_entries', wraps=first._load_navigation_entries):
                    first._entries_ready = False
                    first._root_node()
                    self.assertIsNotNone(find_item(first, 'N-child'))
                    first._entries_ready = True
                deadline=perf_counter()+4
                while not json.loads(childfile.read_text())['working'] and perf_counter()<deadline:
                    first.sync();self.app.processEvents()
                self.assertTrue(json.loads(childfile.read_text())['working'])
                self.assertTrue(json.loads(parent.read_text())['working'])
                self.assertEqual(find_item(first,'N-demo').checkState(0),Qt.CheckState.Checked)
                self.assertEqual(find_item(first,'N-child').icon(0).cacheKey(),
                                 first._niche_icon('business_portfolio/niches/demo/child', True).cacheKey())
                deadline=perf_counter()+4
                while (find_item(second,'N-child') is None or find_item(second,'N-child').checkState(0)!=Qt.CheckState.Checked) and perf_counter()<deadline:
                    second.sync();self.app.processEvents()
                self.assertEqual(find_item(second,'N-child').checkState(0),Qt.CheckState.Checked)
                find_item(first,'N-demo').setCheckState(0,Qt.CheckState.Unchecked)
                self.assertTrue(json.loads(parent.read_text())['working'])
                self.assertEqual(find_item(first,'N-demo').checkState(0),Qt.CheckState.Checked)
                find_item(first,'N-child').setCheckState(0,Qt.CheckState.Unchecked)
                self.assertTrue(json.loads(parent.read_text())['working'])
                self.assertFalse(json.loads(childfile.read_text())['working'])
            finally:
                for window in windows:window.close()
                host.close()

    def test_history_contains_both_preserved_archives(self):
        repo = Path(__file__).resolve().parents[2]
        names = {name for name, _ in history_entries(repo)}
        self.assertTrue(any('/2026-11-15-legacy/niches/' in name and name.endswith('.md') for name in names))
        self.assertTrue(any('/2026-11-15-taxonomy-view-v1/niches/' in name and name.endswith('.md')
                            for name in names))

    @unittest.skipUnless(Dashboard, 'Windows-only Computer Bridge integration')
    def test_two_chat_windows_share_mode_but_not_selection(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'DEMO-001').relative_to(repo).as_posix()
            (repo / 'source.py').write_text('answer = 42\n', encoding='utf-8')
            (repo / '.env').write_text('secret', encoding='utf-8')
            host = ManagerHost(repo, root / 'state')
            dashboard = SimpleNamespace(
                manager=host, runtime=SimpleNamespace(stop=lambda: None), workspace_windows={},
                cancel_bridge_work=lambda: None, show_computer_access=lambda: None, styleSheet=lambda: '',
            )
            try:
                a, b = [host.workspace(client, {}) for client in ('a' * 32, 'b' * 32)]
                Dashboard.show_workspace(dashboard, a)
                Dashboard.show_workspace(dashboard, b)
                first, second = dashboard.workspace_windows.values()
                self.assertGreaterEqual(first.tree.width(), 270)
                Dashboard.show_workspace(dashboard, a)
                self.assertEqual(len(dashboard.workspace_windows), 2)
                self.assertNotEqual(first.workspace_id, second.workspace_id)
                self.assertTrue(first.select('source.py'))
                self.assertEqual(first.preview.toPlainText(), 'answer = 42\n')
                self.assertNotIn('source.py', [name for name, _ in project_entries(repo)])
                self.assertIn(record, [name for name, _ in project_entries(repo)])
                self.assertEqual(first.tree.topLevelItem(0).childCount(), 1)
                self.assertEqual(second.workspace_state['selection'], 'business_portfolio/niches')
                self.assertTrue(second.select(record))
                self.assertEqual(first.workspace_state['selection'], 'source.py')
                self.assertIn('DEMO-001', second.preview.toPlainText())
                self.assertTrue(second.project_tabs.isHidden())
                self.assertTrue(second.project_progress.isVisible())
                self.assertIn('Next step:', second.project_overview.toPlainText())
                self.assertIn('Progress percentage: not measured.', second.project_tasks.toPlainText())
                for item in (second.tree.topLevelItem(0), second.tree.topLevelItem(0).child(0)):
                    second._expand(item)
                self.assertEqual(second.tree.topLevelItem(0).childCount(), 1)
                self.assertEqual(search_paths(repo, '.env'), [])
                self.assertFalse(hasattr(first, 'panel'))
                self.assertFalse(hasattr(first, 'stop_worker'))
                self.assertFalse(hasattr(first, 'mode'))
                first.host.coordinator.set_mode('afk')  # Old clients cannot change the new policy.
                second.sync()
                self.assertEqual(second.host.control()['mode'], 'human')
                self.assertEqual(host.control()['mode'], 'human')
                first.close()
                self.assertIn(second.workspace_id, dashboard.workspace_windows)
                self.assertEqual(host.get_workspace(first.workspace_id)['selection'], 'source.py')
                reopened = host.workspace('a' * 32, {})
                Dashboard.show_workspace(dashboard, reopened)
                self.assertEqual(dashboard.workspace_windows[reopened['id']].workspace_state['selection'], 'source.py')
            finally:
                for window in list(dashboard.workspace_windows.values()):
                    window.close()
                host.close()

    def test_project_folder_navigation_and_independent_completed_receipts(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);repo=root/'repo'
            old=_record(repo,'DEMO-009')
            folder=old.parent/'demo-009-example'
            (folder/'work').mkdir(parents=True)
            (folder/'work'/'.gitkeep').write_text('')
            project=folder/'project.md'
            project.write_bytes(old.read_bytes())
            old.unlink()
            relative=project.relative_to(repo).as_posix()
            entries=dict(project_entries(repo))
            self.assertIs(entries.get(relative),False)
            self.assertNotIn(folder.relative_to(repo).as_posix(),entries)
            from portfolio_manager.project_lifecycle import set_phase,read_completions
            host=ManagerHost(repo,root/'state');window=None
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow
                window=WorkspaceWindow(host,host.workspace('9'*32,{}),on_emergency=lambda:None,
                                       on_stop_all=lambda:None,on_access=lambda:None,on_close=lambda _:None)
                window._entry_future.result(timeout=10)
                window.sync()
                self.assertTrue(window.select(relative))
                self.assertTrue(window.project_tabs.isHidden())
                self.assertFalse(window.project_progress.isHidden())
                self.assertIn('work',window.project_files.toPlainText())
                set_phase(repo,relative,'working_phase_3',actor='codex',evidence='Build checked.')
                set_phase(repo,relative,'working_phase_4',actor='codex',evidence='Release checked.')
                window.sync()
                receipt=set_phase(repo,relative,'complete',actor='codex',evidence='Marketing checked.',description='Fictional completed project',
                    sale_urls=['https://example.org/shop'],marketing_urls=['https://example.org/post'])
                self.assertEqual(len(read_completions(repo)),1)
                window.sync()
                window._change_view('completed')
                window._entry_future.result(timeout=10)
                window.sync()
                self.assertTrue(window.select(Path(receipt['snapshot']).relative_to(repo).as_posix()))
                self.assertFalse(window.completed_detail.isHidden())
                self.assertIn('https://example.org/shop',window.completed_detail.toHtml())
                project.unlink()
                self.assertEqual(len(read_completions(repo)),1)
            finally:
                if window:window.close()
                host.close()

    def test_project_phase_control_uses_validated_transitions(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            legacy = _record(repo, 'DEMO-015')
            folder = legacy.parent / 'demo-015'
            folder.mkdir()
            record = folder / 'project.md'
            legacy.rename(record)
            (folder / 'work').mkdir()
            host = ManagerHost(repo, root / 'state')
            window = None
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow
                window = WorkspaceWindow(host, host.workspace('b' * 32, {}),
                                         on_emergency=lambda: None, on_stop_all=lambda: None,
                                         on_access=lambda _: None, on_close=lambda _: None)
                selection = record.relative_to(repo).as_posix()
                window._preview(selection)
                self.assertFalse(window.phase_controls.isHidden())
                self.assertEqual(window.phase_selector.currentData(), 'working_phase_2')
                self.assertEqual([control.text() for control in window.visibility_filters.values()],
                                 ['Show franchises', 'Show projects', 'Show finished projects', 'Show tasks'])
                window.phase_selector.setCurrentIndex(window.phase_selector.findData('working_phase_3'))
                from PySide6.QtWidgets import QMessageBox
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                    window._apply_project_phase()
                from business_portfolio.tools.build_browser import parse_project
                meta, _ = parse_project(record.read_text(encoding='utf-8'), selection)
                self.assertEqual(meta['project_phase'], 'working_phase_3')
                self.assertEqual(window.phase_selector.currentData(), 'working_phase_3')
                window.phase_selector.setCurrentIndex(window.phase_selector.findData('working_phase_2'))
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                    window._apply_project_phase()
                meta, _ = parse_project(record.read_text(encoding='utf-8'), selection)
                self.assertEqual(meta['project_phase'], 'working_phase_2')

                # The owner can demote a completed project directly to Phase 2.
                # Verified completion itself remains Codex-only.
                from portfolio_manager.project_lifecycle import set_phase, read_completions
                set_phase(repo, selection, 'working_phase_3', actor='codex', evidence='Build checked.')
                set_phase(repo, selection, 'working_phase_4', actor='codex', evidence='Release checked.')
                set_phase(repo, selection, 'complete', actor='codex', evidence='Marketing checked.', description='Verified fixture',
                          sale_urls=['https://example.org/release'],
                          marketing_urls=['https://example.org/announcement'])
                window._preview(selection)
                self.assertEqual(window.phase_selector.currentData(), 'complete')
                self.assertFalse(window.phase_selector.model().item(
                    window.phase_selector.findData('complete')).isEnabled())
                window.phase_selector.setCurrentIndex(window.phase_selector.findData('working_phase_2'))
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                    window._apply_project_phase()
                meta, _ = parse_project(record.read_text(encoding='utf-8'), selection)
                self.assertEqual(meta['project_phase'], 'working_phase_2')
                self.assertEqual(read_completions(repo), [])
            finally:
                if window:
                    window.close()
                host.close()

    def test_optional_repository_explorer_loads_without_blocking(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            _record(repo, 'DEMO-003')
            (repo / 'architecture.html').write_text('ordinary repository file', encoding='utf-8')
            host = ManagerHost(repo, root / 'state')
            window = None
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow
                workspace = host.workspace('e' * 32, {})
                window = WorkspaceWindow(host, workspace, on_emergency=lambda: None,
                                         on_stop_all=lambda: None, on_access=lambda: None,
                                         on_close=lambda _: None)
                self.assertNotIn('architecture.html', [name for name, _ in project_entries(repo)])
                # Browse ordinary files through a separate view.
                self.assertEqual([control.text() for control in window.visibility_filters.values()],
                                 ['Show franchises', 'Show projects', 'Show finished projects', 'Show tasks'])
                window._change_view('files')
                deadline = perf_counter() + 3
                while window._file_loads and perf_counter() < deadline:
                    window.sync()
                    self.app.processEvents()
                self.assertFalse(window._file_loads)
                self.assertIn('architecture.html', [window.tree.topLevelItem(0).child(i).data(0, ROLE)
                    for i in range(window.tree.topLevelItem(0).childCount())])
                self.assertTrue(window.select('architecture.html'))
                self.assertEqual(window.preview.toPlainText(), 'ordinary repository file')
            finally:
                if window:
                    window.close()
                host.close()

    def test_project_tree_omits_unrelated_files_and_expands_without_scanning(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'repo'
            record = _record(repo, 'DEMO-002').relative_to(repo).as_posix()
            (repo / 'architecture.html').write_text('unrelated', encoding='utf-8')
            (repo / 'business_portfolio' / 'niches' / 'unrelated.txt').write_text('unrelated', encoding='utf-8')
            host = ManagerHost(repo, root / 'state')
            workspace = host.workspace('c' * 32, {})
            other = host.workspace('d' * 32, {})
            window = None
            other_window = None
            try:
                from portfolio_manager.workspace_window import WorkspaceWindow
                window = WorkspaceWindow(host, workspace, on_emergency=lambda: None,
                                         on_stop_all=lambda: None, on_access=lambda: None,
                                         on_close=lambda _: None)
                other_window = WorkspaceWindow(host, other, on_emergency=lambda: None,
                                               on_stop_all=lambda: None, on_access=lambda: None,
                                               on_close=lambda _: None)
                names = [name for name, _ in project_entries(repo)]
                self.assertIn(record, names)
                self.assertNotIn('architecture.html', names)
                self.assertNotIn('business_portfolio/niches/unrelated.txt', names)
                with patch('portfolio_manager.workspace_window.children', side_effect=AssertionError('filesystem scan')):
                    parent = window.tree.topLevelItem(0)
                    while parent.childCount():
                        parent.setExpanded(True)
                        parent = parent.child(0)
                    self.app.processEvents()
                folder = str(Path(record).parent.parent).replace('\\', '/')
                host.select(workspace['id'], folder)
                window.sync()
                self.assertEqual(window.workspace_state['selection'], folder)
                self.assertEqual(window.tree.currentItem().data(0, ROLE), folder)
                started = perf_counter()
                for _ in range(30):
                    window.tree.topLevelItem(0).setExpanded(False)
                    window.tree.topLevelItem(0).setExpanded(True)
                    window.sync()
                    other_window.sync()
                    self.app.processEvents()
                self.assertLess(perf_counter() - started, 5)
                self.assertEqual(other_window.workspace_state['selection'], 'business_portfolio/niches')
            finally:
                if window:
                    window.close()
                if other_window:
                    other_window.close()
                host.close()
