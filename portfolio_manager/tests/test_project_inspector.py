"""Native inspector data, grouped checklist and narrow-screen regressions."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QProgressBar, QPushButton, QScrollArea, QToolButton
from portfolio_manager.project_inspector import (ProjectInspector, checklist_tasks, inspector_data,
                                                  recorded_links, _date_hint)
from portfolio_manager.theme import apply_theme

QT_PROCESS_ISOLATION = True


def record(ident='DEMO-001'):
    return dict(id=ident, title='A sample project', workflow_version=3, project_phase='working_phase_3',
                niche_path='demo', priority='P1', due_date='2030-01-01', work_state='blocked',
                commercial_validation='unvalidated', next_action='Check the release requirements.',
                description='Project purpose and buyer value.', platforms_proposed=['Godot', 'GitHub'],
                platforms_verified=['Godot'], last_reviewed='2026-11-01',
                sale_links=['https://example.test/product'], marketing_links=['https://example.test/promotion'],
                public_results=[{'label': 'Local evidence', 'path': 'results/DEMO-001/result.txt'}])


class ProjectInspectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_grouped_tasks_preserve_continuations_and_skip_code(self):
        body = ('- [ ] General task\n'
                '## Build\n- [x] Finished task\n'
                '### Verification\n- [ ] First line\n  Second line with requirements\n'
                '    Third line\n'
                '  - [ ] Nested item\n'
                '\x60\x60\x60text\n- [ ] Not a real task\n\x60\x60\x60\n'
                '## Release\n- [X] Final task\n')
        tasks = checklist_tasks(body)
        self.assertEqual([task.group for task in tasks],
                         ['General tasks', 'Build', 'Build / Verification', 'Build / Verification', 'Release'])
        self.assertEqual(tasks[2].text, 'First line\nSecond line with requirements\nThird line')
        self.assertEqual([task.done for task in tasks], [False, True, False, False, True])

    def test_links_are_grouped_and_unsafe_protocols_not_clickable(self):
        from datetime import date
        data = record()
        data['other_links'] = ['javascript:alert(1)', 'file:///secret', 'https://user:pw@example.test/',
                               'https://example.test/source', 'https://example.test/source']
        links = recorded_links(data)
        self.assertEqual(list(links), ['Product / access', 'Marketing', 'Other resources', 'Recorded results'])
        self.assertEqual(links['Other resources'], (('example.test', 'https://example.test/source', True),))
        self.assertFalse(links['Recorded results'][0][2])
        self.assertEqual(_date_hint('2026-12-08', 'working_phase_3', date(2026, 12, 9)),
                         ('1 day overdue (UTC)', 'warning'))
        self.assertEqual(_date_hint('2026-12-08', 'complete', date(2026, 12, 9)), ('Original deadline', ''))

    def test_dashboard_shows_truthful_progress_and_interactive_task_browser(self):
        body = '## Phase 3 release\nPhase 3 completion estimate: 40% (best guess)\n'
        body += ''.join(f'- [ ] Recorded task {i}: ' + 'A detailed requirement that wraps. ' * 5 + '\n'
                        for i in range(24))
        body += '- [x] Verified fixture task\n'
        meta = record()
        dashboard = ProjectInspector('progress')
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(dashboard)
        apply_theme(scroll)
        # Applying a window theme must preserve the inspector's local card styles.
        dashboard.set_record(inspector_data(meta, body, body, 60, True))
        scroll.resize(420, 620)
        scroll.show()
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(dashboard.findChild(QProgressBar, 'inspectorProgress').value(), 60)
        self.assertIn('Phase 3 of 4', dashboard.findChild(QLabel, 'inspectorCurrentPhase').text())
        self.assertEqual(dashboard.findChild(QLabel, 'inspectorDeadline').text(), '2030-01-01')
        self.assertEqual(dashboard.findChild(QLabel, 'inspectorNextAction').text(), meta['next_action'])
        section = dashboard.task_section
        self.assertEqual(len(section.findChildren(QLabel, 'inspectorTaskText')), 10)
        section.more.click()
        self.assertEqual(len(section.findChildren(QLabel, 'inspectorTaskText')), 20)
        section.search.setText('Recorded task 23')
        self.assertEqual(len(section.findChildren(QLabel, 'inspectorTaskText')), 1)
        self.assertIn('Recorded task 23', section.findChild(QLabel, 'inspectorTaskText').text())
        section.search.clear()
        section.filters['completed'].click()
        self.assertEqual(section.findChild(QLabel, 'inspectorTaskText').text(), 'Verified fixture task')
        dashboard.set_record(inspector_data(meta, body + '\n', body + '\n', 60, True))
        self.assertEqual(dashboard.task_section.mode, 'completed')
        no_estimate = body.replace('Phase 3 completion estimate: 40% (best guess)\n', '')
        dashboard.set_record(inspector_data(record('DEMO-002'), no_estimate, no_estimate, 50, False))
        self.assertEqual(dashboard.task_section.mode, 'remaining')
        self.assertIn('estimate missing', dashboard.findChild(QLabel, 'inspectorEstimate').text())
        for width in (310, 420, 700, 310):
            with self.subTest(width=width):
                scroll.resize(width, 620)
                for _ in range(5):
                    self.app.processEvents()
                self.assertEqual(scroll.horizontalScrollBar().maximum(), 0,
                                 f'viewport={scroll.viewport().width()}, dashboard={dashboard.width()}, '
                                 f'minimum={dashboard.minimumSizeHint().width()}')
                self.assertLessEqual(dashboard.width(), scroll.viewport().width())
                phases = [dashboard.findChild(QFrame, f'inspectorPhase{i}') for i in range(1, 5)]
                rows = {phase.mapTo(dashboard, QPoint(0, 0)).y() for phase in phases}
                if width == 310:
                    self.assertGreater(len(rows), 1, 'Phase cards must reflow on narrow screens.')
                if width == 700:
                    self.assertEqual(len(rows), 1, 'Four phase cards fit side-by-side on wider screens.')
                for button in dashboard.task_section.findChildren(QToolButton):
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(),
                                            'Task filter labels must not be clipped.')
                for label in dashboard.task_section.findChildren(QLabel, 'inspectorTaskText'):
                    self.assertTrue(label.sizePolicy().hasHeightForWidth())
                    self.assertGreaterEqual(label.height() + 2, label.heightForWidth(label.width()),
                                            'The full wrapped task must fit in its allocated row.')
        scroll.close()

    def test_overview_uses_structured_sections_and_keeps_full_record(self):
        meta = record()
        body = '## Original research\nAll original evidence remains accessible.'
        data = inspector_data(meta, body, body, 50, False)
        dashboard = ProjectInspector('overview')
        dashboard.set_record(data)
        self.assertEqual(dashboard.findChild(QLabel, 'inspectorDescription').text(), meta['description'])
        self.assertEqual(len(dashboard.findChildren(QLabel, 'inspectorLink')), 2)
        self.assertIsNotNone(dashboard.findChild(QPushButton, 'inspectorReadRecord'))
        self.assertEqual(dashboard.data['raw'], body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(dashboard)
        apply_theme(scroll)
        scroll.resize(310, 620)
        scroll.show()
        for _ in range(5):
            self.app.processEvents()
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        self.assertLessEqual(dashboard.width(), scroll.viewport().width())
        scroll.close()

