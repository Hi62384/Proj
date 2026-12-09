"""Independent views of the shared Portfolio Manager controller."""
from concurrent.futures import ThreadPoolExecutor
import os
import json
import html
import hashlib
from pathlib import Path, PurePosixPath
import re
import sqlite3
import time

from PySide6.QtCore import QEvent, QRect, QSize, QSettings, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QIcon, QImageReader, QPainter, QPixmap, QTextOption
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSplitter, QTextBrowser,
                               QSizePolicy, QStackedWidget, QStyle, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from business_portfolio.tools.build_browser import project_niche_folder
from .prompt_text import configure_project_day_limit
from .theme import GOLD, MUTED, DANGER, apply_theme, primary, danger
from .record_icons import record_icon
from .creation_panel import CreationPanel
from .applications import EMPLOYMENT_NICHE
from .contracts import CONTRACT_NICHES
from .content_history import CONTENT_PATH
from .private_projects import STATES as PRIVATE_PROJECT_STATES, private_project_id
from .workspace import account_selection_id, account_completion_selection, context_path
from business_portfolio.tools.project_ownership import account_owner
from business_portfolio.tools.franchise_hierarchy import FranchiseHierarchy
from business_portfolio.tools.income_models import income_model, display_phase, PRODUCT


ROLE = int(Qt.ItemDataRole.UserRole)


class WorkingProjectsList(QListWidget):
    """Keep each project row within the available list width, including on resize."""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_project_rows()

    def resize_project_rows(self):
        width = max(1, self.viewport().width() - 2 * self.spacing())
        for index in range(self.count()):
            item = self.item(index)
            row = self.itemWidget(item)
            if row is None:
                continue
            row.setFixedWidth(width)
            label = row.findChild(QLabel, 'working_project_name')
            bar = row.findChild(QProgressBar)
            info = row.findChild(QLabel, 'working_project_phase')
            title = item.data(Qt.ItemDataRole.AccessibleTextRole)
            label.setText(label.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, max(1, width - 12)))
            height = label.fontMetrics().height() + info.fontMetrics().height() + bar.sizeHint().height() + 12
            item.setSizeHint(QSize(width, height))


PHASE_LABELS = {
    'working_phase_1': 'Phase 1 · Research',
    'working_phase_2': 'Phase 2 · Build & test',
    'working_phase_3': 'Phase 3 · Release',
    'working_phase_4': 'Phase 4 · Marketing',
    'complete': 'Complete · Verified',
}
PROMPTS = {
    'research': ('working_phase_1', 'PHASE_1_RESEARCH_MEGAPROMPT.md', 'Phase 1a · Complete research'),
    'idea': ('working_phase_1', 'PHASE_1_IDEA_MEGAPROMPT.md', 'Phase 1a · Research my idea'),
    'recheck': ('working_phase_1', 'PHASE_1_RECHECK_REPLACE_MEGAPROMPT.md', 'Phase 1b · Complete verification'),
    'phase2': ('working_phase_2', 'PHASE_2_BUILD_MEGAPROMPT.md', 'Build'),
    'phase3': ('working_phase_3', 'PHASE_3_RELEASE_MEGAPROMPT.md', 'Release'),
    'phase4': ('working_phase_4', 'PHASE_4_MARKETING_MEGAPROMPT.md', 'Marketing'),
}


NICHE_ID_ROLE = ROLE + 2
WORKING_ROLE = ROLE + 3
RECORD_WORKING_ROLE = ROLE + 6
PROJECT_RELATION_ROLE = ROLE + 4
RECORD_FILTER_ROLE = ROLE + 5


def _matches_platforms(platforms, expression, match_all):
    desired = {tag.strip().casefold() for tag in expression.split(',') if tag.strip()}
    actual = {tag.casefold() for tag in platforms if isinstance(tag, str)}
    return not desired or (desired <= actual if match_all else bool(desired & actual))


def _project_platforms(meta):
    platforms = []
    for field in ('platforms_proposed', 'platforms_supported', 'platforms_approved',
                  'platforms_verified', 'platform_tags'):
        tags = meta.get(field, [])
        if isinstance(tags, list):
            platforms.extend(tag for tag in tags if isinstance(tag, str))
    return platforms
MAX_PREVIEW = 128_000
IMAGE_FORMATS = {'.png': b'png', '.jpg': b'jpeg', '.jpeg': b'jpeg', '.bmp': b'bmp',
                 '.gif': b'gif', '.webp': b'webp', '.ico': b'ico'}
TEXT_SUFFIXES = {'.txt', '.md', '.py', '.js', '.jsx', '.ts', '.tsx', '.css', '.html',
                 '.json', '.csv', '.tsv', '.yaml', '.yml', '.toml', '.ini', '.ps1', '.cmd',
                 '.sql', '.xml', '.rst', '.bat', '.sh', '.svg', '.go', '.rs', '.java', '.cs'}


def children(repo, parent):
    """List visible entries without following aliases or exposing blocked paths."""
    found = []
    for child in parent.iterdir():
        name = child.relative_to(repo).as_posix()
        try:
            path = context_path(repo, name)
        except (ValueError, OSError):
            continue
        found.append((name, path.is_dir()))
    return sorted(found, key=lambda item: (not item[1], item[0].casefold()))


def folder_preview(repo, selection):
    """Read a folder preview off the UI thread."""
    path = context_path(repo, selection)
    entries = children(repo, path)
    names = [PurePosixPath(name).name + ('/' if directory else '') for name, directory in entries[:50]]
    contents = '\n'.join(names) if names else 'This folder has no visible items.'
    if (path / 'NICHE.json').is_file():
        contents = 'Research opportunities, or create a standalone project or franchise in this niche.\n\n' + contents
    if len(entries) > 50:
        contents += f'\n… and {len(entries) - 50} more items.'
    summary, readme_name, readme_signature = '', None, ()
    for name, directory in entries:
        if not directory and PurePosixPath(name).name.casefold() in {'readme', 'readme.md', 'readme.txt'}:
            try:
                readme = context_path(repo, name)
                with readme.open('rb') as file:
                    data = file.read(4001)
                if b'\x00' not in data:
                    info = readme.stat()
                    readme_name = name
                    readme_signature = (info.st_mtime_ns, info.st_ctime_ns, info.st_size)
                    summary = '\n\n' + data[:4000].decode('utf-8', errors='replace').strip()
                    if len(data) > 4000:
                        summary += '\n…'
            except (ValueError, OSError):
                pass
            break
    return f'{selection}{summary}\n\n{contents}', readme_name, readme_signature


def search_paths(repo, query):
    return [(name, directory) for name, directory in project_entries(repo)
            if query in name.casefold()][:100]


def project_record_leaf(name):
    item = PurePosixPath(name)
    return (item.name == 'project.md' or
            (item.parent.name == 'projects' and item.suffix.lower() == '.md'))


def overall_project_progress(meta, body):
    """Estimate four equally weighted phases, without inventing missing estimates."""
    from business_portfolio.tools.project_workflow import phase_of, progress_estimate
    phase = phase_of(meta)
    if phase == 'complete':
        return 100, True
    number = int(phase[-1])
    estimate = progress_estimate(meta, body)
    return min(99, round((number - 1) * 25 + (int(estimate) / 4 if estimate is not None else 0))), estimate is not None


def hierarchy_project_progress(project_id, projects, paths, completed=()):
    """Estimate a project and each descendant once, with equal project weights."""
    projects = dict(projects)
    paths = dict(paths)
    for receipt in completed:
        ident = receipt.get('id')
        parent = receipt.get('parent_project')
        if isinstance(ident, str) and isinstance(parent, str) and ident not in projects:
            projects[ident] = {'id': ident, 'parent_project': parent,
                               'workflow_version': 3, 'project_phase': 'complete'}
            paths[ident] = ('', '')
    members = []
    for ident, meta in projects.items():
        cursor, seen = ident, set()
        while cursor in projects and cursor not in seen:
            if cursor == project_id:
                members.append(ident)
                break
            seen.add(cursor)
            cursor = projects[cursor].get('parent_project')
    values = [overall_project_progress(projects[ident], paths[ident][1]) for ident in members]
    if not values:
        return 0, False
    progress = round(sum(value for value, _ in values) / len(values))
    if any(value < 100 for value, _ in values):
        progress = min(progress, 99)
    return progress, all(measured for _, measured in values)


def tree_parent(name):
    item = PurePosixPath(name)
    if item.name == 'project.md':
        parent = item.parent.parent
        return (parent.parent if parent.name == 'projects' else parent).as_posix()
    if project_record_leaf(name):
        return item.parent.parent.as_posix()
    return item.parent.as_posix()


def navigation_files(repo):
    """Find niche metadata and records without traversing any project work tree."""
    base = repo / 'business_portfolio/niches'
    metadata, records = [], []
    if not base.is_dir():
        return metadata, records
    for folder, dirs, files in os.walk(base, followlinks=False):
        here = Path(folder)
        dirs[:] = [name for name in dirs if not name.startswith('.') and
                   name not in {'private', '__pycache__'} and not (here / name).is_symlink()]
        if here.name == 'projects':
            records.extend(here / name for name in files if name.lower().endswith('.md'))
            records.extend(here / name / 'project.md' for name in dirs
                           if (here / name / 'project.md').is_file())
            dirs[:] = []
        elif 'project.md' in files and (here.parent / 'NICHE.json').is_file():
            records.append(here / 'project.md')
            dirs[:] = []
        elif 'NICHE.json' in files:
            metadata.append(here / 'NICHE.json')
    return metadata, records


def project_entries(repo, niches=None):
    """Keep project.md visible as the leaf, hiding its enclosing project folder."""
    base = repo / 'business_portfolio' / 'niches'
    visible = set()
    niches = niche_entries(repo) if niches is None else niches
    for name, *_ in niches:
        visible.add((name, True))
        for parent in PurePosixPath(name).parents:
            if parent.as_posix() != '.':
                visible.add((parent.as_posix(), True))
    if not base.is_dir():
        return sorted(visible)
    _, records = navigation_files(repo)
    for item in records:
        try:
            name = context_path(repo, item).relative_to(repo).as_posix()
        except (ValueError, OSError):
            continue
        visible.add((name, False))
        parent = PurePosixPath(tree_parent(name))
        for ancestor in (parent, *parent.parents):
            if ancestor.as_posix() != '.':
                visible.add((ancestor.as_posix(), True))
    priorities = {row[0]: row[3] for row in niches}
    return sorted(visible, key=lambda item: (item[0].count('/'),
                                            priorities.get(item[0], 999), item[0].casefold()))


def completed_entries(repo):
    """The completed-project navigation is independent of source project files."""
    from .project_lifecycle import read_completions
    base = 'business_portfolio/completed_projects'
    visible = {(base, True), ('business_portfolio', True)}
    for record in read_completions(repo):
        visible.add((base + '/' + record['id'] + '.json', False))
    return sorted(visible, key=lambda item: (item[0].count('/'), item[0].casefold()))


def navigation_signature(repo):
    """Detect imports and phase changes without scanning project work trees."""
    rows = []
    metadata, records = navigation_files(repo)
    for target in [repo / 'business_portfolio/niches', *metadata, *records]:
        try:
            info = target.stat()
            rows.append((str(target), info.st_mtime_ns, info.st_size))
        except OSError:
            pass
    completed = repo / 'business_portfolio/completed_projects'
    if completed.is_dir():
        for target in (completed, *completed.glob('*.json')):
            try:
                info = target.stat()
                rows.append((str(target), info.st_mtime_ns, info.st_size))
            except OSError:
                pass
    return tuple(sorted(rows))

def history_entries(repo):
    """Archived canonical records remain selectable without a repository-wide scan."""
    visible = set()
    archive = repo / 'business_portfolio' / 'archive'
    for snapshot in ('2026-11-15-legacy', '2026-11-15-taxonomy-view-v1'):
        base = archive / snapshot / 'niches'
        if not base.is_dir():
            continue
        for folder, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [name for name in dirs if not name.startswith('.') and
                       not (Path(folder) / name).is_symlink()]
            if Path(folder).name != 'projects':
                continue
            for file in files:
                if not file.lower().endswith('.md'):
                    continue
                try:
                    relative = context_path(repo, Path(folder) / file).relative_to(repo)
                except (ValueError, OSError):
                    continue
                visible.add((relative.as_posix(), False))
                for parent in relative.parents:
                    if parent.as_posix() != '.':
                        visible.add((parent.as_posix(), True))
    return sorted(visible, key=lambda item: (item[0].count('/'), item[0].casefold()))


def niche_entries(repo):
    """Show the complete active category/niche hierarchy in declared order."""
    base = repo / 'business_portfolio' / 'niches'
    rows = []
    if not base.is_dir():
        return rows
    metadata_paths, records = navigation_files(repo)
    project_folders = [repo / tree_parent(record.relative_to(repo).as_posix())
                       for record in records if not record.is_symlink()]
    for metadata in metadata_paths:
        folder = metadata.parent
        try:
            relative = context_path(repo, folder).relative_to(repo).as_posix()
            meta = json.loads(metadata.read_text(encoding='utf-8'))
            if meta.get('path') != folder.relative_to(base).as_posix():
                continue
            count = sum(parent.is_relative_to(folder) for parent in project_folders)
            rows.append((relative, meta['title'], count, meta.get('priority', 999),
                         meta['id'], meta.get('working', False), meta.get('parent')))
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return sorted(rows, key=lambda row: (row[0].count('/'), row[3], row[1].casefold()))


class WorkspaceWindow(QMainWindow):
    def __init__(self, host, workspace, *, on_emergency, on_stop_all, on_access, on_close, on_resume=None):
        super().__init__()
        self.host = host
        self.repo = Path(host.repo).resolve()
        self.workspace_id = workspace['id']
        self.workspace_state = None
        self._closing = False
        self.on_close = on_close
        self._search = None
        self._search_query = None
        self._pending_search = None
        self._search_view = False
        self._preview_signature = None
        self._preview_readme = None
        self._preview_future = None
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='workspace-files')
        self._milestone_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='workspace-milestones')
        # Browser/index generation can take seconds on Windows. Keep writes off
        # the Qt event loop and separate from navigation/preview workers.
        self._creation_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='workspace-create')
        self._project_creation = None
        self._project_field_edit = None
        self._project_deletion = None
        self._worker_start = None
        self._worker_scope = None
        self.worker_manager_panel = None
        self.finances_panel = None
        self._project_entries = []
        self._account_rows = []
        self._private_projects = []
        self._account_completions = []
        self._account_completion_revision = None
        self._private_draft_states = {}
        self._account_overview_revision = None
        self._next_account_check = 0.0
        self._working_records = None
        self._history_entries = []
        self._completed_entries = []
        self._niche_entries = []
        self._working_signature = None
        self._working_project_ids = None
        self._working_list_dirty = True
        self._milestone_future = None
        self._milestone_values = {}
        self._managed_project_values = {}
        self._next_milestone_check = 0
        self._signature_future = None
        self._next_signature_check = 0.0
        self._research_prompt = None
        self._management_evidence_future = None
        self._budget_setting = self.repo / 'business_portfolio' / '.research_prompt_budget'
        self._days_setting = self.repo / 'business_portfolio' / '.research_prompt_days'
        self._entry_future = self._pool.submit(self._load_navigation_entries, self.repo)
        self._entries_ready = False
        self._tree_mode = 'projects'
        self._navigation_settings = QSettings(str(self.host.coordinator.db_path.parent / 'navigation.ini'),
                                              QSettings.Format.IniFormat)
        self._expanded_records = set(self._navigation_settings.value('expanded/' + self.workspace_id, [], type=list))
        self._file_loads = {}
        self._folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        marked = self._folder_icon.pixmap(32, 32)
        painter = QPainter(marked)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor('white'))
        painter.setBrush(QColor('#16835d'))
        painter.drawEllipse(20, 1, 10, 10)
        painter.end()
        self._working_folder_icon = QIcon(marked)
        self._niche_icons = {}
        self._file_icon = record_icon('project')
        self._franchise_icon = record_icon('franchise')
        self._phase_icons = {}
        for phase, symbol, color in (('working_phase_1', '1', '#526e7a'),
                                      ('working_phase_2', '2', '#3377ad'),
                                      ('working_phase_3', '3', '#ad722a'),
                                      ('working_phase_4', '4', '#8753a7'),
                                      ('complete', '✓', '#20865a')):
            pixmap = self._file_icon.pixmap(32, 32)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor('#ffffff'))
            painter.setBrush(QColor(color))
            painter.drawEllipse(17, 1, 14, 14)
            font = painter.font()
            font.setBold(True)
            font.setPixelSize(10)
            painter.setFont(font)
            painter.drawText(QRect(17, 1, 14, 14), Qt.AlignmentFlag.AlignCenter, symbol)
            painter.end()
            self._phase_icons[phase] = QIcon(pixmap)
        self.setWindowTitle('Portfolio Manager | Chat ' + self.workspace_id)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1280, 820)
        self.setMinimumSize(900, 600)
        frame = QWidget(self)
        frame.setObjectName('workspaceFrame')
        apply_theme(self)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        self.selection_label = QLabel('Portfolio Manager')
        self.selection_label.setTextFormat(Qt.TextFormat.PlainText)
        self.selection_label.setStyleSheet(f'font-size: 22px; font-weight: 600; color: {GOLD};')
        header.addWidget(self.selection_label, 1)
        self.working_count = QLabel('0 working niches')
        self.working_count.setAccessibleName('Working niche count')
        header.addWidget(self.working_count)
        self.chat_label = QLabel('Chat ' + self.workspace_id)
        self.chat_label.setTextFormat(Qt.TextFormat.PlainText)
        self.chat_label.setAccessibleName('Current project or chat')
        self.chat_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        header.addWidget(self.chat_label)
        self.resume_after_stop = QPushButton('Resume after stop')
        self.resume_after_stop.setAccessibleName('Resume after stop')
        self.resume_after_stop.setToolTip('Clear the stopped state without starting background workers.')
        self.resume_after_stop.setEnabled(on_resume is not None)
        if on_resume is not None:
            self.resume_after_stop.clicked.connect(on_resume)
        header.addWidget(self.resume_after_stop)
        more = QPushButton('⋯')
        more.setAccessibleName('More options')
        menu = QMenu(more)
        self.worker_manager_action = menu.addAction('Worker manager')
        self.worker_manager_action.setVisible(False)
        self.worker_manager_action.setCheckable(True)
        self.worker_manager_action.toggled.connect(self._show_worker_manager)
        self.finances_action = menu.addAction('Financial performance')
        self.finances_action.setCheckable(True)
        self.finances_action.toggled.connect(self._show_finances)
        menu.addAction('Resource limits…', self._edit_resources)
        menu.addAction('Restore removed records…', self._restore_removed_records)
        self._worker_stop_all = on_stop_all
        self._worker_emergency = on_emergency
        if on_access is not None:
            menu.addAction('Computer Access', on_access)
        menu.addAction('Emergency Stop', on_emergency)
        more.setMenu(menu)
        header.addWidget(more)
        layout.addLayout(header)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.hide()
        self._workspace_pages = QStackedWidget()
        self._explorer_page = self._make_explorer()
        self._workspace_pages.addWidget(self._explorer_page)
        layout.addWidget(self._workspace_pages, 1)
        layout.addWidget(self.notice)
        self.setCentralWidget(frame)
        panels = (self.project_overview, self.project_files, self.project_results,
                  self.project_tasks, self.project_record)
        self._drop_targets = (frame, self.tree, self.tree.viewport(), self.preview,
                              self.preview.viewport(), self.project_tabs, self.image_scroll,
                              *panels, *(panel.viewport() for panel in panels))
        self.setAcceptDrops(True)
        for widget in self._drop_targets:
            widget.setAcceptDrops(True)
            widget.installEventFilter(self)
        self._sync = QTimer(self)
        self._sync.setInterval(400)
        self._sync.timeout.connect(self.sync)
        self.apply_workspace(workspace)
        self.sync()
        self._sync.start()

    def _show_worker_manager(self, visible):
        if visible:
            self.finances_action.setChecked(False)
            if self.worker_manager_panel is None:
                from .ui import ManagerPanel

                self.worker_manager_panel = ManagerPanel(
                    self.host.coordinator, self.host.supervisor, self._worker_emergency,
                    on_stop_all=self._stop_worker_services, on_context=self.select,
                    start_context_worker=self._start_local_worker, can_start_context=self._can_start_worker,
                    context_worker=lambda: self.workspace_state.get('worker_id'),
                    candidate_host=self.host, prepare_context_development=self._prepare_worker_development,
                    show_all_workers=True)
                self._workspace_pages.addWidget(self.worker_manager_panel)
            self._sync_worker_scope(self.workspace_state['selection'])
            self.worker_manager_panel.set_polling(True)
            self._workspace_pages.setCurrentWidget(self.worker_manager_panel)
        else:
            self._workspace_pages.setCurrentWidget(self._explorer_page)
            self.worker_manager_panel.set_polling(False)
        self.worker_manager_action.setText('Back to Projects' if visible else 'Worker manager')

    def _show_finances(self, visible):
        if visible:
            self.worker_manager_action.setChecked(False)
            if self.finances_panel is None:
                from .finance_panel import FinancePanel

                self.finances_panel = FinancePanel(self.host.finances, self._creation_pool)
                self._workspace_pages.addWidget(self.finances_panel)
            self._workspace_pages.setCurrentWidget(self.finances_panel)
            selection = self.workspace_state['selection']
            if selection == self.finances_panel.selection:
                self.finances_panel.refresh()
            else:
                self.finances_panel.set_selection(selection)
        else:
            self._workspace_pages.setCurrentWidget(self._explorer_page)
        self.finances_action.setText('Back to Projects' if visible else 'Financial performance')

    def _edit_resources(self):
        from .resource_dialog import ResourceDialog

        dialog = ResourceDialog(self, self.host.resources, self.host.account_browsers, self.host.finances)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _open_graphical_worker(self):
        from business_portfolio.tools.build_browser import parse_project, project_record_path
        from .graphical_dialog import GraphicalDialog

        try:
            selection = self.workspace_state['selection']
            record = context_path(self.repo, selection)
            if record.name != 'project.md' or not project_record_path(record):
                raise ValueError('Select an active project to open its graphical worker.')
            metadata, _ = parse_project(record.read_text(encoding='utf-8'), selection)
            dialog = GraphicalDialog(self, self.host.graphical, metadata['id'], record.parent / 'work')
            dialog.show()
        except (OSError, ValueError) as error:
            self.notice.setText(str(error)[:350])
            self.notice.show()

    def _sync_worker_scope(self, selection):
        if self.worker_manager_panel is None:
            return
        root = self.host.coordinator.niches
        folder, record, available = root, None, False
        try:
            path = context_path(self.repo, selection)
        except (ValueError, OSError):
            pass
        else:
            if path.is_relative_to(root):
                if path.is_dir():
                    folder, available = path, True
                elif project_record_leaf(selection):
                    folder, record, available = project_niche_folder(path), selection, True
        scope = (folder.relative_to(self.repo).as_posix(), record, available)
        self._worker_scope = scope
        self.worker_manager_panel.set_workspace_scope(*scope[:2], available=available)

    def _can_start_worker(self):
        return bool(self._worker_scope and self._worker_scope[2] and self._worker_start is None)

    def _stop_worker_services(self):
        self.host.stop_workspace_services()
        if self._worker_stop_all is not None:
            self._worker_stop_all()

    def _queue_worker_start(self, operation, workspace, *args):
        if not self._can_start_worker():
            raise ValueError('Select a portfolio project or niche and wait for any worker start to finish.')
        panel = self.worker_manager_panel
        panel.notice.setText('Starting the selected local worker…')
        panel.start.setEnabled(False)
        panel.develop.setEnabled(False)
        self._worker_start = self._creation_pool.submit(
            operation, self.workspace_id, *args,
            expected_selection=workspace['selection'], expected_revision=workspace['revision'])

    def _start_local_worker(self):
        self._queue_worker_start(self.host.start_workspace_worker, self.workspace_state)

    def _prepare_worker_development(self):
        workspace = self.workspace_state
        project = self._current_project()
        if project is None:
            raise ValueError('Select a portfolio project before starting development.')
        work = project[0].parent / 'work'
        initial = work if work.is_dir() else project[0].parent
        folder = QFileDialog.getExistingDirectory(self, 'Choose the project work or source folder', str(initial))
        if folder:
            self._queue_worker_start(self.host.prepare_selected_development, workspace, folder)

    def _finish_worker_start(self):
        if self._worker_start is None or not self._worker_start.done():
            return
        future, self._worker_start = self._worker_start, None
        panel = self.worker_manager_panel
        try:
            future.result()
        except Exception as error:
            panel.notice.setText(str(error)[:600])
        else:
            panel.notice.setText('Worker assigned. Follow its progress in Workers.')
        panel.refresh()

    def _make_explorer(self):
        splitter = QSplitter()
        navigator = QWidget()
        navigator.setMinimumWidth(300)
        layout = QVBoxLayout(navigator)
        self.view_mode = QComboBox()
        self.view_mode.setAccessibleName('Workspace section')
        self.view_mode.addItem('Projects', 'projects')
        self.view_mode.addItem('Finished Projects', 'completed')
        self.view_mode.addItem('Files', 'files')
        self.view_mode.activated.connect(self._change_view)
        layout.addWidget(self.view_mode)
        self.view_mode.hide()  # Retained for external workspace clients.
        visibility = QHBoxLayout()
        self.tree_visibility = {}
        for label, kind in (('Franchises', 'account'), ('Projects', 'finite'), ('Finished', 'finished')):
            check = QCheckBox(label)
            check.setAccessibleName('Show ' + ('finished projects' if kind == 'finished' else label.lower()))
            check.setChecked(self._navigation_settings.value('show/' + kind, True, type=bool))
            self.tree_visibility[kind] = check
            visibility.addWidget(check)
        layout.addLayout(visibility)
        self.tree_type_filter, self.tree_platform_filter, self.tree_match_all = self._record_filters(
            layout, 'Tree', self._apply_tree_filters)
        self.tree_type_filter.hide()
        self.tree_match_all.hide()
        for check in self.tree_visibility.values():
            check.toggled.connect(self._tree_visibility_changed)
        self.find = QLineEdit()
        self.find.setAccessibleName('Search projects')
        self.find.setPlaceholderText('Search projects, then press Enter')
        self.find.returnPressed.connect(self._find_files)
        layout.addWidget(self.find)
        self.search_status = QLabel()
        self.search_status.setWordWrap(True)
        self.search_status.hide()
        layout.addWidget(self.search_status)
        self.tree = QTreeWidget()
        self.tree.viewport().installEventFilter(self)
        self.tree.setMinimumHeight(120)
        self.tree.setHeaderLabels(['Projects', 'Progress', 'Due date'])
        self.tree.setColumnWidth(1, 64)
        self.tree.setColumnWidth(2, 90)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tree.setIndentation(14)
        self.tree.itemSelectionChanged.connect(self._select_file)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemExpanded.connect(self._remember_expansion)
        self.tree.itemCollapsed.connect(self._remember_expansion)
        self.tree.itemChanged.connect(self._niche_working_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_context_menu)
        layout.addWidget(self.tree, 1)
        self.working_projects_label = QLabel('Working projects')
        layout.addWidget(self.working_projects_label)
        self.work_type_filter, self.work_platform_filter, self.work_match_all = self._record_filters(
            layout, 'Working projects', self._refresh_work_filter)
        self.work_type_filter.hide()
        self.work_match_all.hide()
        self.work_priority = QComboBox()
        self.work_priority.setAccessibleName('Working projects priority')
        self.work_priority.addItems(['Any priority', 'P1', 'P2', 'P3', 'BUNDLE', 'DEFER', 'PRESERVE', 'INTEGRATE'])
        self.work_priority.currentIndexChanged.connect(self._refresh_work_filter)
        self.work_due = QComboBox()
        self.work_due.setAccessibleName('Working projects deadline')
        for label in ('Any deadline', 'Overdue', 'Upcoming', 'No deadline'):
            self.work_due.addItem(label)
        self.work_due.currentIndexChanged.connect(self._refresh_work_filter)
        self.work_status = QComboBox()
        self.work_status.setAccessibleName('Working projects status')
        self.work_status.addItems(['Any status', 'Working', 'Queued', 'Waiting', 'Blocked',
                                   'Active', 'Planning', 'Paused', 'Discontinued', 'Finished'])
        self.work_status.currentIndexChanged.connect(self._refresh_work_filter)
        work_filters = QHBoxLayout()
        for control in (self.work_priority, self.work_due, self.work_status):
            work_filters.addWidget(control)
        layout.addLayout(work_filters)
        for control in (self.work_priority, self.work_due, self.work_status):
            control.hide()
        self.work_sort = QComboBox()
        self.work_sort.setAccessibleName('Organize working projects')
        for label, key in (('Organize: Due date ↑', 'due'), ('Due date ↓', 'due_desc'),
                           ('Progress ↑', 'progress'), ('Progress ↓', 'progress_desc'),
                           ('Priority', 'priority'), ('Recently updated', 'updated'),
                           ('Recently created', 'created'), ('Name A–Z', 'name')):
            self.work_sort.addItem(label, key)
        index = self.work_sort.findData(self._navigation_settings.value('work/sort', 'due'))
        self.work_sort.setCurrentIndex(max(0, index))
        self.work_sort.currentIndexChanged.connect(self._working_sort_changed)
        layout.addWidget(self.work_sort)
        self.working_projects_list = WorkingProjectsList()
        self.working_projects_list.setAccessibleName('Working projects')
        self.working_projects_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.working_projects_list.setMinimumHeight(120)
        self.working_projects_list.setSpacing(2)
        self.working_projects_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.working_projects_list.itemClicked.connect(self._open_working_project)
        self.working_projects_list.itemActivated.connect(self._open_working_project)
        layout.addWidget(self.working_projects_list, 1)
        splitter.addWidget(navigator)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Selected file or folder preview')
        self.completed_detail = QTextBrowser()
        self.completed_detail.setAccessibleName('Completed project details and links')
        self.completed_detail.setOpenExternalLinks(True)
        self.completed_detail.hide()
        self.project_tabs = QTabWidget()
        self.project_tabs.setAccessibleName('Project details')
        self.project_overview = QPlainTextEdit()
        self.project_files = QPlainTextEdit()
        self.project_results = QPlainTextEdit()
        self.project_tasks = QPlainTextEdit()
        self.project_record = QPlainTextEdit()
        for title, panel in [('Overview', self.project_overview), ('Files', self.project_files),
                             ('Results', self.project_results), ('Tasks & Progress', self.project_tasks),
                             ('Complete record', self.project_record)]:
            panel.setReadOnly(True)
            self.project_tabs.addTab(panel, title)
        self.project_tabs.hide()
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.image_scroll = QScrollArea()
        self.image_scroll.setWidget(self.image)
        detail = QWidget()
        details = QVBoxLayout(detail)
        self.project_working = QCheckBox('Working on this project')
        self.project_working.setToolTip('Mark this project for your working list. This does not start work or authorize actions.')
        self.project_working.toggled.connect(self._set_project_working)
        self.project_working.hide()
        details.addWidget(self.project_working)
        self.project_planning = QWidget()
        planning = QHBoxLayout(self.project_planning)
        planning.setContentsMargins(0, 0, 0, 0)
        self.deadline_label = QLabel()
        planning.addWidget(self.deadline_label, 1)
        self.edit_deadline = QPushButton('Edit deadline')
        self.edit_deadline.clicked.connect(self._edit_project_deadline)
        planning.addWidget(self.edit_deadline)
        self.new_child_project = QPushButton('Create Subproject')
        self.new_child_project.clicked.connect(lambda: self._new_project(nested=True))
        planning.addWidget(self.new_child_project)
        self.new_child_franchise = QPushButton('Create Subfranchise')
        self.new_child_franchise.clicked.connect(self._new_income_account)
        planning.addWidget(self.new_child_franchise)
        details.addWidget(self.project_planning)
        self.continuing_project = QCheckBox('Continue after parent project completes')
        self.continuing_project.clicked.connect(self._set_continuing_project)
        details.addWidget(self.continuing_project)
        self.deadline_rationale = QLabel()
        self.deadline_rationale.setTextFormat(Qt.TextFormat.PlainText)
        self.deadline_rationale.setWordWrap(True)
        self.deadline_rationale.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.deadline_rationale.hide()
        details.addWidget(self.deadline_rationale)
        self.edit_project_platforms = QPushButton('Edit project platform tags')
        self.edit_project_platforms.clicked.connect(self._edit_project_tags)
        self.edit_project_priority = QPushButton('Edit priority…')
        self.edit_project_priority.clicked.connect(self._edit_priority)
        self.edit_project_effort = QPushButton('Edit effort…')
        self.edit_project_effort.clicked.connect(self._edit_effort)
        self.move_project_button = QPushButton('Move Project…')
        self.move_project_button.clicked.connect(self._move_project)
        self.project_classification = QWidget()
        project_classification = QGridLayout(self.project_classification)
        project_classification.setContentsMargins(0, 0, 0, 0)
        project_classification.addWidget(self.edit_project_platforms, 0, 0)
        project_classification.addWidget(self.edit_project_priority, 0, 1)
        project_classification.addWidget(self.edit_project_effort, 1, 0)
        project_classification.addWidget(self.move_project_button, 1, 1)
        details.addWidget(self.project_classification)
        self.niche_tools = QWidget()
        niche_layout = QHBoxLayout(self.niche_tools)
        niche_layout.setContentsMargins(0, 0, 0, 0)
        self.new_project = QPushButton('Create Project')
        primary(self.new_project)
        self.new_project.clicked.connect(self._new_project)
        self.new_niche = QPushButton('New niche folder')
        self.new_niche.clicked.connect(self._new_niche)
        self.delete_niche = QPushButton('Delete niche')
        danger(self.delete_niche)
        self.delete_niche.clicked.connect(self._delete_niche)
        for button in (self.new_project, self.new_niche, self.delete_niche):
            niche_layout.addWidget(button)
        details.addWidget(self.niche_tools)
        self.niche_accounts = QWidget()
        accounts_layout = QFormLayout(self.niche_accounts)
        self.account_choice = QComboBox()
        self.account_choice.setAccessibleName('Franchises in this niche')
        accounts_layout.addRow('Franchises', self.account_choice)
        self.account_history = QPlainTextEdit()
        self.account_history.setAccessibleName('Selected franchise history')
        self.account_history.setReadOnly(True)
        self.account_history.setMaximumHeight(145)
        accounts_layout.addRow(self.account_history)
        self.open_completed_files = QPushButton('Open completed project files…')
        self.open_completed_files.clicked.connect(self._open_completed_account_files)
        accounts_layout.addRow(self.open_completed_files)
        self.completed_private = QPushButton('Completed private projects…')
        self.completed_private.clicked.connect(self._open_completed_private_project)
        accounts_layout.addRow(self.completed_private)
        self.account_choice.currentIndexChanged.connect(self._show_income_account)
        self.new_account_project = QPushButton('Create Subproject')
        self.new_account_project.clicked.connect(lambda: self._new_project(for_account=True))
        self.account_choice.currentIndexChanged.connect(
            lambda: self.new_account_project.setEnabled(self.account_choice.currentData() is not None))
        self.new_account_project.setEnabled(False)
        accounts_layout.addRow(self.new_account_project)
        self.edit_account_platforms = QPushButton('Edit franchise platform tags')
        self.edit_account_platforms.clicked.connect(self._edit_account_tags)
        accounts_layout.addRow(self.edit_account_platforms)
        self.edit_account_status = QPushButton('Change franchise status…')
        self.edit_account_status.clicked.connect(self._edit_account_status)
        accounts_layout.addRow(self.edit_account_status)
        self.move_franchise = QPushButton('Move Franchise…')
        self.move_franchise.clicked.connect(self._move_franchise)
        accounts_layout.addRow(self.move_franchise)
        self.account_notes = QPushButton('Private franchise notes…')
        self.account_notes.clicked.connect(self._open_account_notes)
        accounts_layout.addRow(self.account_notes)
        self.new_account = QPushButton('Create Franchise')
        primary(self.new_account)
        self.new_account.clicked.connect(self._new_income_account)
        accounts_layout.addRow(self.new_account)
        details.addWidget(self.niche_accounts)
        self.creation_fields = QWidget()
        creation_form = QFormLayout(self.creation_fields)
        self.creation_name = QLineEdit()
        self.creation_idea = QPlainTextEdit()
        self.creation_idea.setMaximumHeight(75)
        creation_form.addRow('New record name', self.creation_name)
        creation_form.addRow('Initial idea (optional)', self.creation_idea)
        self.private_creation_actions = QWidget()
        private_actions = QHBoxLayout(self.private_creation_actions)
        private_actions.setContentsMargins(0, 0, 0, 0)
        private_child = QPushButton('Create Subproject')
        private_child.clicked.connect(self._new_private_subproject)
        private_franchise = QPushButton('Create Subfranchise')
        private_franchise.clicked.connect(self._new_income_account)
        private_actions.addWidget(private_child)
        private_actions.addWidget(private_franchise)
        creation_form.addRow(self.private_creation_actions)
        details.addWidget(self.creation_fields)
        self.schedule_reviews = QPushButton('Scheduled reviews…')
        self.schedule_reviews.clicked.connect(self._edit_schedules)
        self.schedule_reviews.hide()
        details.addWidget(self.schedule_reviews)
        self.job_applications = QPushButton('Job applications…')
        self.job_applications.clicked.connect(self._open_job_applications)
        self.job_applications.hide()
        details.addWidget(self.job_applications)
        self.contract_opportunities = QPushButton('Contracts and opportunities…')
        self.contract_opportunities.clicked.connect(self._open_contracts)
        self.contract_opportunities.hide()
        details.addWidget(self.contract_opportunities)
        self.content_history = QPushButton('Content history…')
        self.content_history.clicked.connect(self._open_content_history)
        self.content_history.hide()
        details.addWidget(self.content_history)
        self.research_tools = QWidget()
        research_layout = QFormLayout(self.research_tools)
        research_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        research_layout.setContentsMargins(0, 0, 0, 0)
        self.research_budget = QLineEdit(self._load_research_budget())
        self.research_budget.setAccessibleName('Budget ceiling in CAD')
        self.research_budget.setPlaceholderText('100')
        self.research_budget.textChanged.connect(self._save_research_budget)
        self.copy_prompt = QPushButton('Copy research prompt')
        self.copy_prompt.setAccessibleName('Copy research prompt')
        self.prompt_menu = QMenu(self.copy_prompt)
        self.copy_prompt.setMenu(self.prompt_menu)
        self._prompt_menu_state = None
        self.budget_label = QLabel('Budget ceiling (CAD)')
        research_layout.addRow(self.budget_label, self.research_budget)
        self.project_days = QLineEdit(self._load_project_days())
        self.project_days.setAccessibleName('Project day limit')
        self.project_days.setPlaceholderText('21')
        self.project_days.textChanged.connect(self._save_project_days)
        self.project_days_label = QLabel('Project day limit')
        research_layout.addRow(self.project_days_label, self.project_days)
        research_layout.addRow(self.copy_prompt)
        self.paste_project = QPushButton('Paste project text')
        self.paste_project.setToolTip('Paste the complete Phase 1b verified record to advance automatically to Phase 2.')
        self.paste_project.clicked.connect(self._paste_project)
        research_layout.addRow(self.paste_project)
        details.addWidget(self.research_tools)
        self.integrated_research = QWidget()
        integrated = QVBoxLayout(self.integrated_research)
        integrated.setContentsMargins(0, 0, 0, 0)
        self.discovery_settings = QWidget()
        settings_form = QFormLayout(self.discovery_settings)
        settings_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        settings_form.setContentsMargins(0, 0, 0, 0)
        self.discovery_budget = QLineEdit(self.research_budget.text())
        self.discovery_days = QLineEdit(self.project_days.text())
        self.discovery_budget.textChanged.connect(self.research_budget.setText)
        self.discovery_days.textChanged.connect(self.project_days.setText)
        settings_form.addRow('Budget ceiling (CAD)', self.discovery_budget)
        settings_form.addRow('Project day limit', self.discovery_days)
        integrated.addWidget(self.discovery_settings)
        research_actions = QVBoxLayout()
        self.start_research = QPushButton('Start integrated research')
        primary(self.start_research)
        self.start_research.clicked.connect(self._start_integrated_research)
        self.manage_account_research = QPushButton('Manage Franchise')
        primary(self.manage_account_research)
        self.manage_account_research.clicked.connect(self._manage_account)
        self.resume_research = QPushButton('Resume research')
        self.resume_research.clicked.connect(lambda: self._research_control('resume'))
        self.stop_research = QPushButton('Stop research')
        danger(self.stop_research)
        self.stop_research.clicked.connect(lambda: self._research_control('stop'))
        for button in (self.start_research, self.manage_account_research, self.resume_research, self.stop_research):
            research_actions.addWidget(button)
        integrated.addLayout(research_actions)
        self.research_status = QLabel()
        self.research_status.setTextFormat(Qt.TextFormat.PlainText)
        self.research_status.setWordWrap(True)
        integrated.addWidget(self.research_status)
        self.research_report = QPlainTextEdit()
        self.research_report.setReadOnly(True)
        self.research_report.setAccessibleName('Integrated research report')
        self.research_report.setMaximumHeight(140)
        integrated.addWidget(self.research_report)
        self.integrated_research.hide()
        details.addWidget(self.integrated_research)
        from .conversation_panel import ConversationPanel
        self.conversation_panel = ConversationPanel(self.host.conversations, self.host.research)
        self.conversation_panel.hide()
        details.addWidget(self.conversation_panel)
        from .communications_panel import CommunicationsPanel
        self.communications_panel = CommunicationsPanel(self.host.communications, self.host.private_projects)
        self.communications_panel.analyze_excerpt.connect(self.conversation_panel.analyze_communication)
        self.communications_panel.open_private_project.connect(self._open_private_project)
        self.communications_panel.hide()
        details.addWidget(self.communications_panel)
        from .private_project_panel import PrivateProjectPanel
        self.private_project_panel = PrivateProjectPanel(self.host.private_projects, self.host.contracts,
                                                         self.host.private_drafts)
        self.private_project_panel.saved.connect(self._refresh_private_project)
        self.private_project_panel.hide()
        details.addWidget(self.private_project_panel, 1)
        from .account_browser_panel import AccountBrowserPanel
        self.account_browser_panel = AccountBrowserPanel(self.host.account_browsers)
        self.account_browser_panel.analyze_excerpt.connect(self.conversation_panel.analyze_browser_excerpt)
        self.account_browser_panel.hide()
        details.addWidget(self.account_browser_panel)
        self.phase_controls = QWidget()
        phase_layout = QHBoxLayout(self.phase_controls)
        phase_layout.setContentsMargins(0, 0, 0, 0)
        phase_layout.addWidget(QLabel('Project phase'))
        self.phase_selector = QComboBox()
        self.phase_selector.setAccessibleName('Project phase')
        for phase, label in PHASE_LABELS.items():
            self.phase_selector.addItem(label, phase)
        self.phase_selector.activated.connect(self._phase_choice_changed)
        phase_layout.addWidget(self.phase_selector, 1)
        self.phase_apply = QPushButton('Advance phase')
        primary(self.phase_apply)
        self.phase_apply.clicked.connect(self._apply_project_phase)
        phase_layout.addWidget(self.phase_apply)
        self.delete_project = QPushButton('Delete project')
        self.delete_project.setAccessibleName('Delete project')
        self.delete_project.setToolTip('Recoverably delete only this project and its work/ folder.')
        self.delete_project.clicked.connect(self._delete_project)
        phase_layout.addWidget(self.delete_project)
        self.open_worker_drafts = QPushButton('Open worker drafts…')
        self.open_worker_drafts.clicked.connect(self._open_worker_drafts)
        phase_layout.addWidget(self.open_worker_drafts)
        self.phase_controls.hide()
        self._phase_project = None
        details.addWidget(self.phase_controls)
        details.addWidget(self.project_tabs)
        details.addWidget(self.completed_detail)
        details.addWidget(self.preview)
        details.addWidget(self.image_scroll)
        self.image_scroll.hide()
        self._arrange_workspace_details(detail, details)
        splitter.addWidget(detail)
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([310, 970])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        self._root_node()
        return splitter

    def _arrange_workspace_details(self, detail, details):
        """Keep independent workspaces usable at ordinary laptop window sizes.

        The old layout stacked every account tool and its expandable contents in
        one fixed-height column. Qt consequently compressed buttons to a few
        pixels. Each workspace now owns a scrollable tab; no tool is discarded.
        """
        self.record_heading = QLabel('Portfolio')
        self.record_heading.setTextFormat(Qt.TextFormat.PlainText)
        self.record_heading.setWordWrap(True)
        self.record_heading.setStyleSheet(f'font-size: 20px; font-weight: 600; color: {GOLD};')
        self.record_header = QWidget()
        header = QHBoxLayout(self.record_header)
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(self.record_heading, 1)
        details.insertWidget(0, self.record_header)
        self.detail_tabs = QTabWidget()
        self.detail_tabs.setAccessibleName('Selected record workspace')
        self.detail_tabs.setUsesScrollButtons(True)
        self._detail_pages = {}
        layouts = {}
        for key, title in (('progress', 'Progress'), ('overview', 'Overview'), ('chat', 'Chat'),
                           ('create', 'Create'), ('research', 'Research'),
                           ('communications', 'Messages'), ('browser', 'Browser'), ('organize', 'Record tools')):
            page = QScrollArea()
            page.setWidgetResizable(True)
            content = QWidget()
            content.setObjectName('detailPageContent')
            content.setMinimumSize(0, 0)
            layout = QVBoxLayout(content)
            layout.setContentsMargins(12, 12, 12, 12)
            layout.setSpacing(10)
            page.setWidget(content)
            self._detail_pages[key] = page
            layouts[key] = layout
            self.detail_tabs.addTab(page, title)
        self.franchise_overview = QTextBrowser()
        self.franchise_overview.setAccessibleName('Franchise overview and retained outcomes')
        self.franchise_overview.setOpenExternalLinks(False)
        self.franchise_overview.setMinimumHeight(260)
        self.franchise_overview.hide()
        self.franchise_status = QTextBrowser()
        self.franchise_status.setOpenExternalLinks(True)
        self.franchise_status.setAccessibleName('Franchise current status')
        layouts['progress'].addWidget(self.franchise_status, 1)
        layouts['overview'].addWidget(self.franchise_overview, 1)
        self.project_progress = QTextBrowser()
        self.project_progress.setOpenExternalLinks(True)
        self.project_progress.setAccessibleName('Project progress')
        layouts['progress'].addWidget(self.project_progress, 1)
        self.project_summary = QTextBrowser()
        self.project_summary.setAccessibleName('Project overview')
        layouts['overview'].addWidget(self.project_summary, 1)
        self.creation_panel = CreationPanel(
            self.host.research,
            lambda: dict(budget=self.research_budget.text().strip(), days=int(self.project_days.text().strip())),
            self._share_creation_context)
        layouts['create'].addWidget(self.creation_panel, 1)
        groups = {
            'progress': (self.project_working, self.deadline_rationale),
            'overview': (self.private_project_panel, self.project_tabs, self.completed_detail, self.preview, self.image_scroll),
            'research': (self.integrated_research, self.research_tools),
            'chat': (self.conversation_panel,),
            'communications': (self.communications_panel,),
            'browser': (self.account_browser_panel,),
            'organize': (self.creation_fields, self.niche_tools, self.project_planning,
                         self.continuing_project, self.project_classification, self.niche_accounts,
                         self.schedule_reviews, self.job_applications, self.contract_opportunities,
                         self.content_history, self.phase_controls),
        }
        for key, widgets in groups.items():
            for widget in widgets:
                details.removeWidget(widget)
                layouts[key].addWidget(widget)
            if key in {'research', 'organize'}:
                layouts[key].addStretch()
        for widget in (self.project_tabs, self.completed_detail, self.preview):
            widget.setMinimumHeight(240)
        self.conversation_panel.transcript.setMaximumHeight(16777215)
        self.conversation_panel.transcript.setMinimumHeight(250)
        self.communications_panel.body.setMaximumHeight(16777215)
        self.communications_panel.body.setMinimumHeight(220)
        self.account_browser_panel.page_text.setMaximumHeight(16777215)
        self.account_browser_panel.page_text.setMinimumHeight(200)
        self.research_report.setMaximumHeight(16777215)
        self.research_report.setMinimumHeight(180)
        # Tabs replace the old collapsed-panel toggles, while retaining their
        # signals for callers that already open a conversation or message view.
        self.conversation_panel.toggle.hide()
        self.account_browser_panel.toggle.setText('Show browser controls')
        self.detail_tabs.currentChanged.connect(self._detail_tab_changed)
        self.conversation_panel.conversation_opened.connect(lambda: self._open_detail_tab('chat'))
        details.addWidget(self.detail_tabs, 1)

    def _open_detail_tab(self, key):
        page = self._detail_pages[key]
        index = self.detail_tabs.indexOf(page)
        if index < 0:
            return
        if not self.detail_tabs.isTabVisible(index):
            # Legacy advanced operations remain accessible through Record tools.
            self._tool_tab = key
            self.detail_tabs.setTabVisible(index, True)
        self.detail_tabs.setCurrentWidget(page)
        self._detail_tab_changed()

    def _detail_tab_changed(self, *_):
        current = self.detail_tabs.currentWidget()
        if getattr(self, '_tool_tab', None) and current is not self._detail_pages[self._tool_tab]:
            previous = self._tool_tab
            self._tool_tab = None
            self.detail_tabs.setTabVisible(self.detail_tabs.indexOf(self._detail_pages[previous]), False)
        if current is self._detail_pages['chat']:
            self.conversation_panel.toggle.setChecked(True)
        elif current is self._detail_pages['communications']:
            self.communications_panel.toggle.setChecked(True)
        elif current is self._detail_pages['browser']:
            self.account_browser_panel.toggle.setChecked(True)

    def _refresh_detail_workspace(self):
        selection = self.workspace_state.get('selection', '.') if self.workspace_state else '.'
        account = account_selection_id(selection)
        private = private_project_id(selection)
        current = self._current_project(selection)
        active = bool(current and current[3] != 'complete')
        subniche = self._tree_mode == 'projects' and self._is_subniche(selection)
        finished = bool(account_completion_selection(selection) or ('/completed_projects/' in selection and selection.endswith('.json')))
        files = self._tree_mode == 'files'
        archive = self._tree_mode == 'history' and selection.endswith('.md')
        blank = not (account or current or private or subniche or finished or files or archive)
        self.record_header.setVisible(not blank)
        self.franchise_overview.setVisible(bool(account))
        self.franchise_status.setVisible(bool(account))
        self.project_summary.setVisible(bool(current))
        self.project_progress.setVisible(bool(current))
        self.project_tabs.setVisible(archive)
        if not files and (current or account or subniche or blank):
            self.preview.hide()
        create = subniche or bool(account) or active
        self.creation_panel.set_scope(selection if create else None)
        availability = {
            'progress': bool(account or current),
            'overview': bool(account or current or private or finished or files or archive),
            'chat': active or bool(private),
            'create': create,
            'research': False, 'communications': False, 'browser': False, 'organize': False,
        }
        tool = getattr(self, '_tool_tab', None)
        if tool and not blank and (account or current or private):
            availability[tool] = True
        self.detail_tabs.setVisible(not blank)
        self.detail_tabs.setTabText(self.detail_tabs.indexOf(self._detail_pages['progress']),
                                    'Current Status' if account else 'Progress')
        for key, visible in availability.items():
            self.detail_tabs.setTabVisible(self.detail_tabs.indexOf(self._detail_pages[key]), visible)
        index = self.detail_tabs.currentIndex()
        if not blank and (index < 0 or not self.detail_tabs.isTabVisible(index)):
            preferred = 'create' if subniche else 'progress' if account or current else 'overview'
            self._open_detail_tab(preferred)

    def _share_creation_context(self, selection):
        from .management_evidence import build_evidence
        account = account_selection_id(selection)
        if not account:
            return {}
        evidence = build_evidence(self.host, account)
        return self._review_management_evidence(evidence)

    def _context_actions(self, selection):
        actions = [('Open in File Explorer', self._open_selected_folder),
                   ('Copy folder path', self._copy_selected_folder)]
        current = self._current_project(selection)
        account = account_selection_id(selection)
        private = private_project_id(selection)
        if current and current[3] != 'complete':
            actions += [('Rename…', self._rename_selected), ('Move…', self._move_project),
                        ('Project properties…', self._open_properties),
                        ('Research and phase tools…', self._open_research_tools),
                        ('Delete project…', self._delete_project)]
        elif current:
            actions.append(('Delete project files…', self._delete_project))
        elif account:
            actions += [('Rename…', self._rename_selected), ('Move…', self._move_franchise),
                        ('Franchise properties…', self._open_properties),
                        ('Messages…', self._open_messages), ('Browser…', self._open_browser),
                        ('Previous conversations…', self._open_legacy_chat), ('Delete franchise…', self._remove_franchise)]
        elif private:
            actions.append(('Properties…', self._open_properties))
            if any(row['id'] == private and row['state'] == 'complete' for row in self._private_projects):
                actions.append(('Remove completed record…', self._remove_completion))
        elif account_completion_selection(selection) or (selection.startswith('business_portfolio/completed_projects/') and selection.endswith('.json')):
            actions.append(('Remove completed record…', self._remove_completion))
        return actions

    def _remove_franchise(self):
        selection = self.workspace_state['selection']
        ident = account_selection_id(selection)
        account = self.host.income_accounts.get(ident) if ident else None
        if not account:
            return
        answer = QMessageBox.question(self, 'Delete franchise', 'Remove this empty franchise? Its history and files remain recoverable. Move dependent projects first. Schedules will be disabled.')
        if answer != QMessageBox.StandardButton.Yes or self.workspace_state['selection'] != selection:
            return
        try:
            self.host.income_accounts.remove(ident, expected=account['title'])
            self.select('business_portfolio/niches')
            self._sync_account_tree()
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _removed_completions(self):
        return set(self._navigation_settings.value('removed_completions', [], type=list))

    def _remove_completion(self):
        selection = self.workspace_state['selection']
        private = private_project_id(selection)
        valid = bool(account_completion_selection(selection) or (selection.startswith('business_portfolio/completed_projects/') and selection.endswith('.json'))
                     or (private and any(row['id'] == private and row['state'] == 'complete' for row in self._private_projects)))
        if not valid:
            return
        if QMessageBox.question(self, 'Remove completed record', 'Hide this completed record from the tree? Its verified receipt and retained files will not be deleted.') != QMessageBox.StandardButton.Yes:
            return
        if self.workspace_state['selection'] != selection:
            return
        removed = self._removed_completions() | {selection}
        self._navigation_settings.setValue('removed_completions', sorted(removed))
        self._navigation_settings.sync()
        self.select('business_portfolio/niches')
        self._apply_tree_filters()

    def _restore_removed_records(self):
        removed = self.host.income_accounts.removed()
        completions = sorted(self._removed_completions())
        choices = {row['title'] + ' · ' + row['id']: ('account', row['id']) for row in removed}
        choices.update({'Completed · ' + path: ('finished', path) for path in completions})
        if not choices:
            QMessageBox.information(self, 'Restore records', 'No removed records.')
            return
        label, accepted = QInputDialog.getItem(self, 'Restore records', 'Record to restore', list(choices), editable=False)
        if not accepted:
            return
        kind, ident = choices[label]
        try:
            if kind == 'account':
                self.host.income_accounts.restore_removed(ident)
                self._sync_account_tree()
            else:
                self._navigation_settings.setValue('removed_completions', sorted(self._removed_completions() - {ident}))
                self._navigation_settings.sync()
                self._apply_tree_filters()
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _tree_context_menu(self, position):
        item = self.tree.itemAt(position)
        if item is None:
            return
        selection = item.data(0, ROLE)
        if not isinstance(selection, str) or not self.select(selection):
            return
        menu = QMenu(self)
        handlers = {}
        for title, handler in self._context_actions(selection):
            handlers[menu.addAction(title)] = handler
        try:
            chosen = menu.exec(self.tree.viewport().mapToGlobal(position))
            if chosen in handlers and self.workspace_state['selection'] == selection:
                handlers[chosen]()
        finally:
            menu.deleteLater()

    def _copy_selected_folder(self):
        from .record_folders import record_folder
        try:
            QApplication.clipboard().setText(str(record_folder(self.host, self.workspace_state['selection'])))
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error))
            self.notice.show()

    def _open_properties(self):
        self._open_detail_tab('organize')

    def _open_research_tools(self):
        self._open_detail_tab('research')

    def _open_messages(self):
        self._open_detail_tab('communications')

    def _open_browser(self):
        self._open_detail_tab('browser')

    def _open_legacy_chat(self):
        self._open_detail_tab('chat')

    def _rename_selected(self):
        from .project_management import set_project_title
        selection = self.workspace_state['selection']
        current = self._current_project(selection)
        account_id = account_selection_id(selection)
        account = self.host.income_accounts.get(account_id) if account_id else None
        if not account and not current:
            return
        old = account['title'] if account else current[2]['title']
        title, accepted = QInputDialog.getText(self, 'Rename', 'Name:', text=old)
        if not accepted or self.workspace_state['selection'] != selection or title.strip() == old:
            return
        try:
            if account:
                self.host.income_accounts.rename(account_id, title, expected=old)
                self._sync_account_tree()
            elif self._project_field_edit is None:
                path = current[0]
                if path.read_text(encoding='utf-8') != current[1]:
                    raise ValueError('The project changed; reload before renaming.')
                expected = hashlib.sha256(path.read_bytes()).hexdigest()
                self._project_field_edit = self._creation_pool.submit(set_project_title, self.repo,
                    selection, title, expected_sha256=expected)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error))
            self.notice.show()

    def _open_selected_folder(self):
        from .record_folders import record_folder
        try:
            folder = record_folder(self.host, self.workspace_state['selection'])
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                raise ValueError('Could not open the selected record folder.')
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error))
            self.notice.show()

    @staticmethod
    def _load_navigation_entries(repo):
        signature = navigation_signature(repo)
        niches = niche_entries(repo)
        return project_entries(repo, niches), history_entries(repo), completed_entries(repo), niches, signature


    def _node(self, parent, name, directory, *, full=False):
        label = name if full else PurePosixPath(name).name
        icon = self._folder_icon if directory else self._file_icon
        tooltip = ''
        relation = None
        filter_data = None
        progress_text, due_text = '', ''
        if not directory and self._tree_mode == 'projects' and project_record_leaf(name):
            try:
                from business_portfolio.tools.build_browser import parse_project
                from .project_lifecycle import project_phase
                record = context_path(self.repo, name)
                meta, body = parse_project(record.read_text(encoding='utf-8'), name)
                stage = project_phase(meta)
                icon = self._phase_icons[stage]
                label, tooltip, filter_data = self._project_tree_details(meta, body, stage)
                relation = (meta['id'], meta.get('parent_project'), meta.get('account_id'))
                progress_text = str(overall_project_progress(meta, body)[0]) + '%'
                due_text = meta.get('due_date') or 'Not set'
            except (OSError, ValueError, KeyError, TypeError):
                label = PurePosixPath(name).stem.replace('-', ' ').title()
        if not directory and '/completed_projects/' in name:
            try:
                record = json.loads(context_path(self.repo, name).read_text(encoding='utf-8'))
                label = record['id'] + ' · ' + record['title']
                icon = self._phase_icons['complete']
                tooltip = 'Durable completion receipt'
                filter_data = ('finished', _project_platforms(record))
                label += ' · Finished ' + str(record.get('completed_at', ''))[:10]
                progress_text = '100%'
                due_text = record.get('due_date') or ''
            except (OSError, ValueError, KeyError, TypeError):
                pass
        item = QTreeWidgetItem(parent, [label, progress_text, due_text])
        item.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
        item.setIcon(0, icon)
        if tooltip:
            item.setToolTip(0, tooltip)
        item.setData(0, ROLE, name)
        item.setData(0, ROLE + 1, directory)
        if relation is not None:
            item.setData(0, PROJECT_RELATION_ROLE, relation)
            if filter_data and filter_data[0] == 'finite':
                self._add_working_check(item, relation[0])
        if filter_data is not None:
            item.setData(0, RECORD_FILTER_ROLE, filter_data)
        if directory:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _add_working_check(self, item, ident):
        item.setData(0, RECORD_WORKING_ROLE, ident)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Checked if ident in self.host.workspaces.working_projects()
                           else Qt.CheckState.Unchecked)
        item.setToolTip(0, item.toolTip(0) + '\nWorking marks this record for your list.')

    def _niche_icon(self, path, working):
        key = (PurePosixPath(path).name, bool(working))
        if key not in self._niche_icons:
            self._niche_icons[key] = record_icon(key[0], GOLD if working else MUTED)
        return self._niche_icons[key]

    @staticmethod
    def _project_tree_details(meta, body, stage):
        label = meta['id'] + ' · ' + meta['title']
        tooltip = display_phase(meta, stage)
        if stage == 'complete':
            completed = next((entry.get('at', '') for entry in reversed(meta.get('phase_history', []))
                              if entry.get('to') == 'complete'), '')
            label += ' · Finished' + (' ' + completed[:10] if completed else '')
        else:
            progress, _ = overall_project_progress(meta, body)
            label += f' · {progress}%'
            if meta.get('due_date'):
                tooltip += '\nDue ' + meta['due_date'] + ' (UTC)'
                label += ' · Due ' + meta['due_date']
                if meta['due_date'] < time.strftime('%Y-%m-%d', time.gmtime()):
                    label += ' · Overdue'
            else:
                label += ' · No deadline'
                tooltip += '\nNo deadline set'
            if meta.get('work_state') == 'blocked':
                label += ' · Blocked'
        return label, tooltip, ('finished' if stage == 'complete' else 'finite', _project_platforms(meta))

    def _remember_expansion(self, item):
        if self._tree_mode != 'projects' or self._search_view:
            return
        selection = item.data(0, ROLE)
        if isinstance(selection, str):
            if item.isExpanded():
                self._expanded_records.add(selection)
            else:
                self._expanded_records.discard(selection)

    def _root_node(self):
        if self._tree_mode == 'projects' and not self._search_view:
            pending = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
            if pending and self._entries_ready:
                self._expanded_records = set()
                for item in pending:
                    if item.isExpanded():
                        self._expanded_records.add(item.data(0, ROLE))
                    pending.extend(item.child(i) for i in range(item.childCount()))
        self._search_view = False
        self._file_loads.clear()  # Tree items are about to be destroyed.
        self.tree.setUpdatesEnabled(False)
        try:
            self._populate_root_node()
            self._apply_tree_filters()
            if self._tree_mode == 'projects':
                with QSignalBlocker(self.tree):
                    pending = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
                    for item in pending:
                        if item.data(0, ROLE) in self._expanded_records:
                            item.setExpanded(True)
                        pending.extend(item.child(i) for i in range(item.childCount()))
        finally:
            self.tree.setUpdatesEnabled(True)

    def _populate_root_node(self):
        with QSignalBlocker(self.tree):
            self.tree.clear()
            root = self._node(self.tree, '.', True, full=True)
            root.setText(0, 'Finished Projects' if self._tree_mode == 'completed' else self.repo.name)
            if not self._entries_ready and not self._niche_entries and self._tree_mode != 'files':
                self._node(root, 'Loading navigation…', False, full=True)
                root.setExpanded(True)
                return
            if self._tree_mode == 'files':
                root.setExpanded(True)
                self._expand(root)
                return
            if self._tree_mode == 'niches':
                nodes = {'.': root}
                for name, title, count, _, ident, working, parent_id in self._niche_entries:
                    parent = PurePosixPath(name).parent.as_posix()
                    missing = []
                    ancestor = parent
                    while ancestor not in nodes:
                        missing.append(ancestor)
                        ancestor = PurePosixPath(ancestor).parent.as_posix()
                    for ancestor in reversed(missing):
                        above = PurePosixPath(ancestor).parent.as_posix()
                        nodes[ancestor] = self._node(nodes[above], ancestor, True)
                    node = self._node(nodes[parent], name, True)
                    nodes[name] = node
                    if parent_id is None:
                        node.setText(0, f'{title} · {self._category_working_count(name)} working · {"Working" if working else "Not Working"}')
                    else:
                        node.setText(0, f'{title} · {count} {"project" if count == 1 else "projects"} · {"Working" if working else "Not Working"}')
                    node.setData(0, NICHE_ID_ROLE, ident)
                    node.setData(0, WORKING_ROLE, working)
                    node.setIcon(0, self._niche_icon(name, working))
                    node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    node.setCheckState(0, Qt.CheckState.Checked if working else Qt.CheckState.Unchecked)
                    node.setToolTip(0, 'Working marks this niche and its parents. It does not start a worker.')
                    if not count:
                        node.setForeground(0, QBrush(QColor(MUTED)))
                        node.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
                root.setExpanded(True)
                return
            nodes = {'.': root}
            entries = (self._history_entries if self._tree_mode == 'history' else
                       self._completed_entries if self._tree_mode == 'completed' else self._project_entries)
            for name, directory in entries:
                parent = tree_parent(name) if self._tree_mode == 'projects' else PurePosixPath(name).parent.as_posix()
                nodes[name] = self._node(nodes[parent], name, directory)
                if self._tree_mode == 'history':
                    labels = {
                        '2026-11-15-legacy': 'Earlier projects',
                        '2026-11-15-taxonomy-view-v1': 'Previous niche layout',
                    }
                    if PurePosixPath(name).name in labels:
                        nodes[name].setText(0, labels[PurePosixPath(name).name])
                if self._tree_mode == 'projects':
                    niche = next((row for row in self._niche_entries if row[0] == name), None)
                    if niche:
                        count = niche[2]
                        is_category = niche[6] is None
                        summary = self._category_working_count(name) if is_category else None
                        label = (f'{niche[1]} · {summary} working · {"Working" if niche[5] else "Not Working"}' if is_category else
                                 f'{niche[1]} · {count} {"project" if count == 1 else "projects"} · {"Working" if niche[5] else "Not Working"}')
                        nodes[name].setText(0, label)
                        nodes[name].setData(0, NICHE_ID_ROLE, niche[4])
                        nodes[name].setData(0, WORKING_ROLE, niche[5])
                        nodes[name].setIcon(0, self._niche_icon(name, niche[5]))
                        nodes[name].setFlags(nodes[name].flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                        nodes[name].setToolTip(0, 'Working marks this niche and its parents. It does not start a worker.')
                        if count == 0:
                            nodes[name].setForeground(0, QBrush(QColor(MUTED)))
                            nodes[name].setChildIndicatorPolicy(
                                QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
            if self._tree_mode == 'projects':
                account_items = {}
                niche_paths = {row[4]: row[0] for row in self._niche_entries}
                for account in self._account_rows:
                    niche = nodes.get(niche_paths.get(account['niche_id']))
                    if niche is None:
                        continue
                    item = QTreeWidgetItem(niche, [f"{account['title']} · {account['status']}"])
                    item.setIcon(0, self._franchise_icon)
                    item.setData(0, ROLE, account['id'].replace('-', ':', 1))
                    item.setData(0, RECORD_FILTER_ROLE, ('account', account['platforms']))
                    self._add_working_check(item, account['id'])
                    account_items[account['id']] = item
                private_items = {}
                for project in self._private_projects:
                    parent = account_items.get(project['account_id'])
                    if parent is None:
                        continue
                    state = project['state']
                    text = project['title'] + ' · ' + PRIVATE_PROJECT_STATES[state]
                    estimate = project['progress_percent']
                    if estimate is not None:
                        text += f' · {estimate}% estimated'
                    if project['due_date']:
                        text += ' · Due ' + project['due_date']
                    item = QTreeWidgetItem(parent, [text])
                    item.setText(1, f'{estimate}%' if estimate is not None else '—')
                    item.setText(2, project['due_date'] or 'Not set')
                    item.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
                    if project['due_date'] and project['due_date'] < time.strftime('%Y-%m-%d', time.gmtime()):
                        item.setForeground(2, QBrush(QColor(DANGER)))
                        text += ' · Overdue'
                        item.setText(0, text)
                    private_items[project['id']] = item
                    item.setData(0, ROLE, 'private-project:' + project['id'])
                    if state != 'complete':
                        self._add_working_check(item, project['id'])
                    else:
                        item.setText(1, '100%')
                    item.setData(0, RECORD_FILTER_ROLE, ('finished' if state == 'complete' else 'finite', project['platform_tags']))
                    item.setIcon(0, self._phase_icons['complete'] if state == 'complete' else self._file_icon)
                    item.setToolTip(0, 'Private franchise project')
                for project in self._private_projects:
                    item = private_items.get(project['id'])
                    parent = private_items.get(project.get('parent_id'))
                    if item is not None and parent is not None:
                        item.parent().removeChild(item)
                        parent.addChild(item)
                records = {}
                for item in nodes.values():
                    relation = item.data(0, PROJECT_RELATION_ROLE)
                    if relation:
                        ident, parent_id, account_id = relation
                        records[ident] = (item, parent_id, account_id)
                for item, parent_id, account_id in records.values():
                    parent = records.get(parent_id)
                    if parent:
                        ancestor = parent[0]
                        while ancestor is not None and ancestor is not item:
                            ancestor = ancestor.parent()
                        if ancestor is None:
                            item.parent().removeChild(item)
                            parent[0].addChild(item)
                    elif account_id in account_items:
                        item.parent().removeChild(item)
                        account_items[account_id].addChild(item)
                for account in self._account_rows:
                    item = account_items.get(account['id'])
                    parent_id = account.get('parent_id')
                    parent_record = records.get(parent_id)
                    parent = parent_record[0] if parent_record else (
                        account_items.get(parent_id) or private_items.get(parent_id))
                    if item is None or parent is None:
                        continue
                    ancestor = parent
                    while ancestor is not None and ancestor is not item:
                        ancestor = ancestor.parent()
                    if ancestor is None:
                        item.parent().removeChild(item)
                        parent.addChild(item)
                finished_root = None
                finished_items = {}
                finished_records = {}
                for name, directory in self._completed_entries:
                    if directory or PurePosixPath(name).stem in records:
                        continue
                    try:
                        receipt = json.loads(context_path(self.repo, name).read_text(encoding='utf-8'))
                    except (OSError, ValueError, TypeError):
                        continue
                    niche_path = niche_paths.get(receipt.get('niche_id'))
                    if niche_path is None and isinstance(receipt.get('niche_path'), str):
                        niche_path = 'business_portfolio/niches/' + receipt['niche_path']
                    if niche_path is None and isinstance(receipt.get('source_project'), str):
                        niche_path = tree_parent(receipt['source_project'])
                    parent = nodes.get(niche_path)
                    if parent is None and finished_root is None:
                        group = 'business_portfolio/completed_projects'
                        finished_root = self._node(nodes.get('business_portfolio', root), group, True)
                        finished_root.setText(0, 'Finished projects')
                    item = self._node(parent or finished_root, name, False)
                    finished_items[receipt.get('id')] = item
                    finished_records[receipt.get('id')] = receipt
                for receipt in self._account_completions:
                    ident = receipt['id']
                    owner = receipt['account_id']
                    if ident in records or ident in finished_items or owner not in account_items:
                        continue
                    selection = 'account-completed:' + owner.removeprefix('account-') + ':' + ident
                    if not account_completion_selection(selection):
                        continue
                    item = QTreeWidgetItem(account_items[owner], [str(receipt.get('title') or ident), '100%', receipt.get('due_date') or 'Not set'])
                    item.setIcon(0, self._phase_icons['complete'])
                    item.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
                    item.setData(0, ROLE, selection)
                    item.setData(0, RECORD_FILTER_ROLE, ('finished', _project_platforms({k: v for k, v in receipt.items() if v is not None})))
                    finished_items[ident] = item
                    finished_records[ident] = receipt
                for ident, item in finished_items.items():
                    receipt = finished_records[ident]
                    parent_id = receipt.get('parent_id') or receipt.get('parent_project')
                    parent = ((records.get(parent_id) or (None,))[0] or finished_items.get(parent_id)
                              or account_items.get(parent_id) or private_items.get(parent_id))
                    if parent is not None and parent is not item:
                        ancestor = parent
                        while ancestor is not None and ancestor is not item:
                            ancestor = ancestor.parent()
                        if ancestor is None:
                            item.parent().removeChild(item)
                            parent.addChild(item)
            if self._tree_mode == 'projects':
                niche_root = nodes.get('business_portfolio/niches')
                if niche_root is not None:
                    while niche_root.childCount():
                        self.tree.addTopLevelItem(niche_root.takeChild(0))
                if finished_root is not None and finished_root.parent() is not None:
                    finished_root.parent().removeChild(finished_root)
                    self.tree.addTopLevelItem(finished_root)
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(root))
            else:
                root.setExpanded(True)

    def _record_filters(self, layout, accessible_name, changed):
        row = QHBoxLayout()
        kind = QComboBox()
        kind.setAccessibleName(accessible_name + ' record type')
        for label, value in (('All records', ''), ('Franchises', 'account'),
                             ('Projects', 'finite'), ('Finished projects', 'finished')):
            kind.addItem(label, value)
        platform = QLineEdit()
        platform.setPlaceholderText('Platforms, comma-separated')
        platform.setAccessibleName(accessible_name + ' platforms')
        match_all = QCheckBox('All')
        match_all.setAccessibleName(accessible_name + ' match all platforms')
        for widget in (kind, platform, match_all):
            row.addWidget(widget)
        kind.currentIndexChanged.connect(changed)
        platform.editingFinished.connect(changed)
        match_all.toggled.connect(changed)
        layout.addLayout(row)
        return kind, platform, match_all

    def _tree_visibility_changed(self, *_):
        for kind, check in self.tree_visibility.items():
            self._navigation_settings.setValue('show/' + kind, check.isChecked())
        self._navigation_settings.sync()
        with QSignalBlocker(self.tree_type_filter):
            self.tree_type_filter.setCurrentIndex(0)
        self._apply_tree_filters()
        item = self.tree.currentItem()
        if item is not None and item.isHidden():
            self.select('business_portfolio/niches')
            self.tree.setCurrentItem(None)

    def _apply_tree_filters(self):
        if self._tree_mode != 'projects' or not hasattr(self, 'tree'):
            return
        kind = self.tree_type_filter.currentData()
        kinds = ({kind} if kind else {key for key, control in self.tree_visibility.items()
                                     if control.isChecked()})
        tags = self.tree_platform_filter.text()
        match_all = self.tree_match_all.isChecked()
        removed = self._removed_completions()
        with QSignalBlocker(self.tree):
            items = [self.tree.topLevelItem(index) for index in range(self.tree.topLevelItemCount())]
            for item in items:
                items.extend(item.child(index) for index in range(item.childCount()))
            for item in reversed(items):
                record = item.data(0, RECORD_FILTER_ROLE)
                matches = bool(record and record[0] in kinds and _matches_platforms(record[1], tags, match_all)
                               and not (record[0] == 'finished' and item.data(0, ROLE) in removed))
                matched_child = any(not item.child(index).isHidden() for index in range(item.childCount()))
                niche = item.data(0, NICHE_ID_ROLE) is not None
                # Search results may contain bare folder items rather than NICHE roles.
                directory = item.data(0, ROLE + 1)
                item.setHidden(not (matches or matched_child or niche or (self._search_view and directory)))
                if record:
                    item.setForeground(0, QBrush() if matches else QBrush(QColor(MUTED)))

    def _working_sort_changed(self, *_):
        self._navigation_settings.setValue('work/sort', self.work_sort.currentData())
        self._navigation_settings.sync()
        self._refresh_work_filter()

    def _refresh_work_filter(self):
        self._working_list_dirty = True
        self._sync_working_projects()

    def _change_view(self):
        self._tree_mode = self.view_mode.currentData()
        self.find.clear()
        self._search = None
        self._pending_search = None
        self.search_status.hide()
        self.tree.setHeaderLabels([self.view_mode.currentText(), 'Progress', 'Due date'])
        self.tree.setColumnHidden(1, self._tree_mode == 'files')
        self.tree.setColumnHidden(2, self._tree_mode == 'files')
        self._root_node()
        if self.workspace_state:
            self._focus_tree(self.workspace_state['selection'])
        self._refresh_prompt_menu()
        if self._tree_mode != 'projects':
            self.phase_controls.hide()
        if self._tree_mode == 'completed' and not any(not entry[1] for entry in self._completed_entries):
            self.preview.setPlainText('No completed projects yet. Verified Phase 4 completions will appear here.')
            self.preview.show()
            self.project_tabs.hide()
            self.completed_detail.hide()

    def _niche_working_changed(self, item, column):
        record_id = item.data(0, RECORD_WORKING_ROLE)
        if column == 0 and record_id:
            try:
                self.host.workspaces.set_project_working(record_id, item.checkState(0) == Qt.CheckState.Checked)
                self._sync_working_projects()
            except (OSError, ValueError, sqlite3.Error) as error:
                with QSignalBlocker(self.tree):
                    item.setCheckState(0, Qt.CheckState.Checked if record_id in self.host.workspaces.working_projects()
                                       else Qt.CheckState.Unchecked)
                self.notice.setText(str(error)[:300])
                self.notice.show()
            return
        if column != 0 or not item.data(0, NICHE_ID_ROLE):
            return
        value = item.checkState(0) == Qt.CheckState.Checked
        if value == item.data(0, WORKING_ROLE):
            return
        from business_portfolio.tools.niche_settings import set_working
        try:
            set_working(self.repo / 'business_portfolio', item.data(0, NICHE_ID_ROLE), value)
            target = next(row for row in self._niche_entries if row[4] == item.data(0, NICHE_ID_ROLE))
            target_path = target[0]
            self._niche_entries = [(*row[:5], value, *row[6:]) if
                row[4] == target[4] or (value and target_path.startswith(row[0] + '/')) else row
                for row in self._niche_entries]
            self._refresh_working_rows()
            self._update_working_count()
            self.notice.setText(('Working' if value else 'Not Working') + ' focus setting saved for ' +
                                item.text(0).split(' · ', 1)[0] + '.')
            self.notice.show()
        except (OSError, ValueError, TimeoutError) as error:
            with QSignalBlocker(self.tree):
                item.setCheckState(0, Qt.CheckState.Checked if item.data(0, WORKING_ROLE) else Qt.CheckState.Unchecked)
            self.notice.setText(str(error)[:300])
            self.notice.show()

    def eventFilter(self, watched, event):
        if self._closing:
            return False
        if (watched is self.tree.viewport() and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
                and self.tree.itemAt(event.position().toPoint()) is None
                and self._tree_mode == 'projects'):
            self.tree.clearSelection()
            self.tree.setCurrentItem(None)
            self.select('business_portfolio/niches')
            return True
        if event.type() in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return self._project_drop_event(event, watched)
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event):
        self._project_drop_event(event)

    def dragMoveEvent(self, event):
        self._project_drop_event(event)

    def dropEvent(self, event):
        self._project_drop_event(event)

    def _drop_niche_from_item(self, item):
        """Choose the hovered niche, not a stale selection from another window."""
        while item is not None:
            if item.data(0, NICHE_ID_ROLE):
                return item.data(0, ROLE)
            item = item.parent()
        return None

    def _project_drop_event(self, event, watched=None):
        urls = event.mimeData().urls()
        if not urls or not all(url.isLocalFile() and url.toLocalFile().lower().endswith('.md') for url in urls):
            event.ignore()
            return False
        if event.type() != QEvent.Type.Drop:
            event.acceptProposedAction()
            return True
        from .project_import import import_projects
        try:
            destination = self.workspace_state['selection']
            if private_project_id(destination):
                raise ValueError('Use the private project editor for confidential work.')
            if watched in (self.tree, self.tree.viewport()) and self._tree_mode in {'projects', 'niches'}:
                location = event.position().toPoint()
                if watched is self.tree:
                    location = self.tree.viewport().mapFrom(self.tree, location)
                item = self.tree.itemAt(location)
                hovered = item.data(0, ROLE) if item is not None else None
                if private_project_id(hovered):
                    raise ValueError('Use the private project editor for confidential work.')
                if hovered and project_record_leaf(hovered):
                    if hovered != self.workspace_state['selection']:
                        raise ValueError('Select that exact project before replacing its file.')
                    destination = hovered
                else:
                    destination = self._drop_niche_from_item(item)
            if not destination:
                raise ValueError('Drop onto a selected project or active niche folder.')
            if project_record_leaf(destination) and self._tree_mode == 'projects':
                if destination != self.workspace_state['selection']:
                    raise ValueError('Select the exact project before replacing its file.')
                if len(urls) != 1:
                    raise ValueError('Drop exactly one Markdown update onto the selected project.')
                from .project_update import replace_project_from_file
                outcome = replace_project_from_file(self.repo, destination, urls[0].toLocalFile())
                self.notice.setText('Project updated: ' + outcome['id'] + '. Phase: ' + outcome['project_phase']
                                    + '. Previous version backed up locally.')
                self._preview(destination)
                self._refresh_project_phase_rows()
            else:
                ids = import_projects(self.repo, destination, [url.toLocalFile() for url in urls])
                self.notice.setText('Imported: ' + ', '.join(ids))
            self.notice.show()
            self._entry_future = self._pool.submit(self._load_navigation_entries, self.repo)
            self._entries_ready = False
            event.acceptProposedAction()
        except (OSError, ValueError, RuntimeError) as error:
            self.notice.setText('Import failed: ' + str(error)[:600])
            self.notice.show()
            event.ignore()
        return True
    def _focus_tree(self, selection, *, reveal=True):
        with QSignalBlocker(self.tree):
            if self._search_view:
                for index in range(self.tree.topLevelItemCount()):
                    item = self.tree.topLevelItem(index)
                    if item.data(0, ROLE) == selection:
                        self.tree.setCurrentItem(item)
                        return
                self.tree.setCurrentItem(None)
                return
            item = self.tree.topLevelItem(0)
            if self._tree_mode == 'projects':
                pending = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
                while pending:
                    candidate = pending.pop()
                    if candidate.data(0, ROLE) == selection:
                        if candidate.isHidden():
                            self.tree.setCurrentItem(None)
                            return
                        if reveal:
                            ancestor = candidate.parent()
                            while ancestor is not None:
                                ancestor.setExpanded(True)
                                ancestor = ancestor.parent()
                        if self.tree.currentItem() is not candidate:
                            self.tree.setCurrentItem(candidate)
                        if reveal:
                            self.tree.scrollToItem(candidate)
                        return
                    pending.extend(candidate.child(i) for i in range(candidate.childCount()))
                return
            else:
                ancestry = (*reversed(PurePosixPath(selection).parents), PurePosixPath(selection))
            for parent in ancestry:
                if parent.as_posix() == '.':
                    continue
                if reveal:
                    item.setExpanded(True)
                item = next((item.child(i) for i in range(item.childCount())
                             if item.child(i).data(0, ROLE) == parent.as_posix()), None)
                if item is None:
                    return
            if self.tree.currentItem() is not item:
                self.tree.setCurrentItem(item)
            if reveal:
                self.tree.scrollToItem(item)

    def reveal_selected_project(self):
        """When opening a project workspace, show its actual tree selection."""
        selection = self.workspace_state.get('selection') if self.workspace_state else None
        if not (account_selection_id(selection) or private_project_id(selection) or account_completion_selection(selection) or self._current_project(selection) or
                (selection and selection.startswith('business_portfolio/completed_projects/'))):
            return
        if self.worker_manager_action.isChecked():
            self.worker_manager_action.setChecked(False)
        if self.finances_action.isChecked():
            self.finances_action.setChecked(False)
        if self._tree_mode != 'projects' or self._search_view or self._search is not None:
            self.view_mode.setCurrentIndex(self.view_mode.findData('projects'))
            self._change_view()
            self._preview(selection)
        self._focus_tree(selection)

    def _expand(self, node):
        if self._tree_mode != 'files' or not node.data(0, ROLE + 1):
            return
        name = node.data(0, ROLE)
        if name in self._file_loads or node.childCount():
            return
        try:
            folder = context_path(self.repo, name)
        except (ValueError, OSError):
            return
        self._file_loads[name] = (node, self._pool.submit(children, self.repo, folder))

    def _find_files(self):
        query = self.find.text().strip().casefold()
        if not query:
            self._search = None
            self._search_query = None
            self._pending_search = None
            self.search_status.hide()
            self._root_node()
            self._focus_tree(self.workspace_state['selection'])
        elif self._search is None:
            self.search_status.setText('Searching files…')
            self.search_status.show()
            self._search_query = query
            entries = (self._history_entries if self._tree_mode == 'history' else
                       self._completed_entries if self._tree_mode == 'completed' else self._project_entries)
            self._search = self._pool.submit(lambda: [(name, directory) for name, directory
                                                       in entries if query in name.casefold()][:100])
        else:
            self.search_status.setText('Searching files…')
            self.search_status.show()
            self._pending_search = query

    def _select_file(self):
        item = self.tree.currentItem()
        if item:
            if not self.select(item.data(0, ROLE)):
                self._focus_tree(self.workspace_state['selection'])

    def select(self, path):
        try:
            update = self.host.select(self.workspace_id, path, revision=self.workspace_state['revision'])
        except (ValueError, OSError, RuntimeError) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()
            self.sync()
            return False
        self.apply_workspace(update)
        return True

    def _finish_project_creation(self):
        """Collect completed project creation on the GUI thread only."""
        pending = self._project_creation
        if pending is None or not pending[1].done():
            return
        original_selection, future = pending
        self._project_creation = None
        self.new_project.setEnabled(True)
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError) as error:
            self.notice.setText('Could not create project: ' + str(error)[:400])
            self.notice.show()
            return
        # User navigation during the build must be respected, not hijacked.
        if (self.workspace_state and
                self.workspace_state.get('selection') == original_selection and
                self._tree_mode == 'projects'):
            self._refresh_after_edit(result['path'])
        else:
            self._entry_future = self._pool.submit(self._load_navigation_entries, self.repo)
            self._entries_ready = False
        self.notice.setText('Empty project created in Phase 1. '
                            'Select it to copy a research prompt.')
        self.notice.show()

    def _finish_project_deletion(self):
        """Apply a completed deletion to this window without changing another selection."""
        pending = self._project_deletion
        if pending is None or not pending[2].done():
            return
        original_selection, parent_selection, future = pending
        self._project_deletion = None
        self.delete_project.setEnabled(True)
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError) as error:
            self.notice.setText('Could not delete project: ' + str(error)[:400])
            self.notice.show()
            return
        if self.workspace_state and self.workspace_state.get('selection') == original_selection:
            self._refresh_after_edit(parent_selection)
        else:
            self._entry_future = self._pool.submit(self._load_navigation_entries, self.repo)
            self._entries_ready = False
        self.notice.setText('Project deleted. Recoverable backup: ' + result['trash_path'])
        self.notice.show()

    def sync(self):
        try:
            self._finish_worker_start()
            self._refresh_milestone_progress()
            self._finish_management_evidence()
            if time.monotonic() >= self._next_account_check:
                self._next_account_check = time.monotonic() + 1
                self._sync_account_tree()
            if self._project_field_edit is not None and self._project_field_edit.done():
                future, self._project_field_edit = self._project_field_edit, None
                self.edit_deadline.setEnabled(True)
                self.edit_project_platforms.setEnabled(True)
                self.edit_project_priority.setEnabled(True)
                self.edit_project_effort.setEnabled(True)
                future.result()
            self._finish_project_creation()
            self._finish_project_deletion()
            if self._entries_ready and self._tree_mode in {'projects', 'niches', 'completed'}:
                if self._signature_future is not None and self._signature_future.done():
                    future, self._signature_future = self._signature_future, None
                    signature = future.result()
                    if self._working_signature is not None and signature != self._working_signature:
                        self._entries_ready = False
                        self._entry_future = self._pool.submit(self._load_navigation_entries, self.repo)
                    self._working_signature = signature
                if self._signature_future is None and time.monotonic() >= self._next_signature_check:
                    self._signature_future = self._pool.submit(self._current_working_signature, self.repo)
                    self._next_signature_check = time.monotonic() + 0.4
            if not self._entries_ready and self._entry_future.done():
                try:
                    projects, history, completed, niches, signature = self._entry_future.result()
                    old_structure = [(r[0], r[1], r[2], r[3], r[4], r[6]) for r in self._niche_entries]
                    new_structure = [(r[0], r[1], r[2], r[3], r[4], r[6]) for r in niches]
                    rebuild = (not self._niche_entries or old_structure != new_structure or
                               projects != self._project_entries or history != self._history_entries or
                               completed != self._completed_entries)
                    self._project_entries, self._history_entries, self._completed_entries, self._niche_entries = projects, history, completed, niches
                    self._working_records = None
                    self._working_list_dirty = True
                    self._entries_ready = True
                    self._working_signature = signature
                    self._update_working_count()
                    self._refresh_account_controls(account_selection_id(self.workspace_state['selection']))
                    if account_selection_id(self.workspace_state['selection']):
                        self._show_income_account()
                    if rebuild and self._tree_mode != 'files':
                        self._root_node()
                        self._focus_tree(self.workspace_state['selection'])
                    else:
                        self._refresh_working_rows()
                        self._refresh_project_phase_rows()
                except (OSError, ValueError, RuntimeError) as error:
                    self.search_status.setText('Could not load project navigation: ' + str(error)[:240])
                    self.search_status.show()
            self.apply_workspace(self.host.get_workspace(self.workspace_id))
            self._refresh_integrated_research()
            self._refresh_detail_workspace()
            self.conversation_panel.refresh()
            self.communications_panel.refresh()
            self.account_browser_panel.refresh()
            self._sync_working_projects()
            if self._preview_future and self._preview_future[1].done():
                selection, future = self._preview_future
                self._preview_future = None
                if self.workspace_state['selection'] == selection:
                    try:
                        contents, readme, signature = future.result()
                        self._preview_readme = readme
                        if self._preview_signature is not None:
                            self._preview_signature = self._preview_signature[:4] + signature
                        self.preview.setPlainText(contents)
                    except (OSError, ValueError, RuntimeError) as error:
                        self.preview.setPlainText('Could not read folder: ' + str(error)[:240])
            for name, (node, future) in list(self._file_loads.items()):
                if not future.done():
                    continue
                del self._file_loads[name]
                try:
                    rows = future.result()
                except (ValueError, OSError):
                    rows = []
                if self._tree_mode == 'files':
                    with QSignalBlocker(self.tree):
                        for child, directory in rows:
                            self._node(node, child, directory)
                        node.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
            if self._search and self._search.done():
                future, self._search = self._search, None
                results = future.result()
                pending, self._pending_search = self._pending_search, None
                if pending and pending != self._search_query:
                    self._search_query = pending
                    entries = (self._history_entries if self._tree_mode == 'history' else
                               self._completed_entries if self._tree_mode == 'completed' else self._project_entries)
                    self._search = self._pool.submit(lambda: [(name, directory) for name, directory
                                                               in entries if pending in name.casefold()][:100])
                else:
                    with QSignalBlocker(self.tree):
                        self.tree.clear()
                        for name, directory in results:
                            self._node(self.tree, name, directory, full=True)
                    self._search_view = True
                    if not results:
                        message = 'No matches found in the folders searched.'
                    elif len(results) == 100:
                        message = 'Showing the first 100 matches. Refine your search for more.'
                    else:
                        message = f'{len(results)} matching files and folders.'
                    self.search_status.setText(message)
                    self.search_status.show()
                    self._focus_tree(self.workspace_state['selection'])
        except (ValueError, OSError, RuntimeError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def apply_workspace(self, workspace):
        previous = self.workspace_state
        if previous and workspace['revision'] < previous['revision']:
            return
        self.workspace_state = workspace
        if previous and previous['selection'] == workspace['selection']:
            self._refresh_preview_if_changed(workspace['selection'])
            # Refresh the visible ancestry as other chats create or remove files.
            # Re-selecting also restores the highlight if a refreshed parent
            # rebuilt its children.
            self._focus_tree(workspace['selection'], reveal=False)
            return
        selection = workspace['selection']
        self._sync_worker_scope(selection)
        if self.finances_action.isChecked():
            self.finances_panel.set_selection(selection)
        self.conversation_panel.set_single_project(bool(self._current_project(selection)))
        self.conversation_panel.set_selection(selection)
        self.communications_panel.set_account(account_selection_id(selection))
        self.account_browser_panel.set_account(account_selection_id(selection))
        self.private_project_panel.set_project(private_project_id(selection))
        self._focus_tree(selection)
        self._preview(selection)
        self._refresh_integrated_research()
        self._tool_tab = None
        self._refresh_detail_workspace()
        if not self.detail_tabs.isHidden():
            preferred = ('create' if self._is_subniche(selection) and self._tree_mode == 'projects'
                         else 'progress' if account_selection_id(selection) or self._current_project(selection)
                         else 'overview')
            self._open_detail_tab(preferred)
        self._working_list_dirty = True
        self._sync_working_projects()

    def _refresh_working_rows(self):
        """Refresh focus states from canonical metadata across connected windows."""
        if self._search_view or self._tree_mode not in {'projects', 'niches'}:
            return
        current = {row[4]: row for row in self._niche_entries}
        with QSignalBlocker(self.tree):
            pending = [self.tree.topLevelItem(index) for index in range(self.tree.topLevelItemCount())]
            while pending:
                item = pending.pop()
                pending.extend(item.child(index) for index in range(item.childCount()))
                ident = item.data(0, NICHE_ID_ROLE)
                if ident in current:
                    row = current[ident]
                    value = row[5]
                    item.setData(0, WORKING_ROLE, value)
                    item.setIcon(0, self._niche_icon(row[0], value))
                    if self._tree_mode == 'niches':
                        item.setCheckState(0, Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
                    status = 'Working' if value else 'Not Working'
                    if row[6] is None:
                        item.setText(0, f'{row[1]} · {self._category_working_count(row[0])} working · {status}')
                    else:
                        item.setText(0, f'{row[1]} · {row[2]} {"project" if row[2] == 1 else "projects"} · {status}')

    def _refresh_project_phase_rows(self):
        """Update icons and names after another chat advances a project phase."""
        if self._tree_mode != 'projects':
            return
        from business_portfolio.tools.build_browser import parse_project
        from .project_lifecycle import project_phase
        with QSignalBlocker(self.tree):
            pending = [self.tree.topLevelItem(index) for index in range(self.tree.topLevelItemCount())]
            while pending:
                item = pending.pop()
                pending.extend(item.child(index) for index in range(item.childCount()))
                name = item.data(0, ROLE)
                directory = item.data(0, ROLE + 1)
                if not directory and isinstance(name, str) and project_record_leaf(name):
                    try:
                        path = context_path(self.repo, name)
                        meta, body = parse_project(path.read_text(encoding='utf-8'), name)
                        stage = project_phase(meta)
                        label, tooltip, filter_data = self._project_tree_details(meta, body, stage)
                        item.setIcon(0, self._phase_icons[stage])
                        item.setText(0, label)
                        item.setText(1, str(overall_project_progress(meta, body)[0]) + '%')
                        item.setText(2, meta.get('due_date') or 'Not set')
                        item.setToolTip(0, tooltip)
                        item.setData(0, RECORD_FILTER_ROLE, filter_data)
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
        self._apply_tree_filters()
        if self.workspace_state:
            self._refresh_prompt_menu(self.workspace_state.get('selection'))

    @staticmethod
    def _current_working_signature(repo):
        # Background jobs must not keep a QWidget alive on their worker thread.
        return navigation_signature(repo)

    def _category_working_count(self, category_path):
        descendants = [row for row in self._niche_entries
                       if row[0].startswith(category_path + '/') and row[5]]
        leaves = [row for row in descendants if not any(
            other[0].startswith(row[0] + '/') for other in descendants)]
        return len(leaves)

    def _update_working_count(self):
        working = [row for row in self._niche_entries if row[5]]
        leaf_count = sum(not any(other[0].startswith(row[0] + '/') for other in self._niche_entries)
                         for row in working)
        self.working_count.setText(f'{leaf_count} working {"niche" if leaf_count == 1 else "niches"}')

    def _load_research_budget(self):
        try:
            value = self._budget_setting.read_text(encoding='utf-8').strip()
            return value if re.fullmatch(r'\d+(?:\.\d{1,2})?', value) else '100'
        except OSError:
            return '100'

    def _load_project_days(self):
        try:
            value = self._days_setting.read_text(encoding='utf-8').strip()
            return value if re.fullmatch(r'[1-9][0-9]{0,5}', value) else '21'
        except OSError:
            return '21'

    def _save_project_days(self, value):
        value = value.strip()
        if not re.fullmatch(r'[1-9][0-9]{0,5}', value):
            return
        try:
            self._days_setting.write_text(value, encoding='utf-8')
        except OSError:
            self.notice.setText('Could not save the project day limit.')
            self.notice.show()

    def _save_research_budget(self, value):
        value = value.strip()
        if not re.fullmatch(r'\d+(?:\.\d{1,2})?', value):
            return
        try:
            self._budget_setting.write_text(value, encoding='utf-8')
        except OSError:
            self.notice.setText('Could not save the research ceiling setting.')
            self.notice.show()

    def _selected_niche(self, selection):
        prefix = 'business_portfolio/niches/'
        if not isinstance(selection, str) or not selection.startswith(prefix):
            return None
        candidate = PurePosixPath(selection)
        metadata = self.repo / candidate / 'NICHE.json'
        try:
            path = context_path(self.repo, metadata)
            meta = json.loads(path.read_text(encoding='utf-8'))
            return meta.get('title')
        except (OSError, ValueError, TypeError):
            return None

    def _is_subniche(self, selection):
        return any(row[0] == selection and row[6] is not None for row in self._niche_entries)

    def _open_worker_drafts(self):
        from .coordinator import _safe_path
        project = self._current_project()
        if project is None:
            return
        project_id = project[2].get('id', '')
        if not isinstance(project_id, str) or not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id):
            return
        selection = self.workspace_state['selection']
        state = self.host.coordinator.db_path.parent
        try:
            base = _safe_path(state, state / 'worker-runs' / project_id)
        except (OSError, ValueError):
            self.notice.setText('No retained worker drafts are available for this project.')
            return
        choices = []
        for run in base.iterdir():
            try:
                run = _safe_path(base, run)
            except (OSError, ValueError):
                continue
            if not run.is_dir():
                continue
            for dirname in ('workspace', 'graphical-exports'):
                try:
                    folder = _safe_path(base, run / dirname)
                except (OSError, ValueError):
                    continue
                if not folder.is_dir():
                    continue
                label = (run.name + ' · graphical exports; unverified' if dirname == 'graphical-exports' else
                         run.name + (' · candidate checkpoint present; recheck required' if
                                     (run / 'verified-development.json').is_file() else ' · unverified draft'))
                choices.append((label, folder))
        choices.sort(reverse=True)
        if not choices:
            self.notice.setText('No retained worker drafts are available for this project.')
            return
        selected, accepted = QInputDialog.getItem(self, 'Retained worker drafts',
                                                   'Choose a private workspace to inspect:',
                                                   [label for label, _ in choices], 0, False)
        if accepted and self.workspace_state['selection'] == selection:
            folder = next(path for label, path in choices if label == selected)
            try:
                folder = _safe_path(base, folder)
            except (OSError, ValueError):
                self.notice.setText('The retained worker folder changed; reopen the list.')
                return
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self.notice.setText('Could not open the retained worker workspace.')

    def _current_project(self, selection=None):
        """Read the complete selected canonical project, never a truncated preview."""
        selection = selection if selection is not None else (
            self.workspace_state.get('selection') if self.workspace_state else '')
        if not isinstance(selection, str) or not project_record_leaf(selection):
            return None
        if not selection.startswith('business_portfolio/niches/'):
            return None
        try:
            from .project_lifecycle import record_path, project_phase
            from business_portfolio.tools.build_browser import parse_project
            path = record_path(self.repo, selection)
            raw = path.read_text(encoding='utf-8')
            meta, _ = parse_project(raw, selection)
            return path, raw, meta, project_phase(meta)
        except (ValueError, OSError, TypeError):
            return None

    def _refresh_milestone_progress(self):
        """Load verified task progress off the UI thread."""
        if self._milestone_future is not None and self._milestone_future.done():
            future, self._milestone_future = self._milestone_future, None
            try:
                snapshot = future.result()
                values = {row['project_id']: row['progress_pct'] for row in snapshot['projects']
                          if row.get('progress_pct') is not None}
                managed = {row['project_id']: row for row in snapshot['projects']
                           if row.get('milestones') or row.get('worker_id')}
                if values != self._milestone_values or managed != self._managed_project_values:
                    self._milestone_values = values
                    self._managed_project_values = managed
                    self._working_list_dirty = True
            except (OSError, ValueError, RuntimeError, sqlite3.Error):
                if self._milestone_values or self._managed_project_values:
                    self._milestone_values = {}
                    self._managed_project_values = {}
                    self._working_list_dirty = True
        if self._milestone_future is None and time.monotonic() >= self._next_milestone_check:
            self._next_milestone_check = time.monotonic() + 2
            self._milestone_future = self._milestone_pool.submit(self.host.coordinator.snapshot)

    def _sync_working_projects(self):
        ids = self.host.workspaces.working_projects()
        if ids != self._working_project_ids:
            self._working_project_ids = ids
            self._working_list_dirty = True
            with QSignalBlocker(self.tree):
                pending = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
                while pending:
                    item = pending.pop()
                    pending.extend(item.child(i) for i in range(item.childCount()))
                    ident = item.data(0, RECORD_WORKING_ROLE)
                    if ident:
                        item.setCheckState(0, Qt.CheckState.Checked if ident in ids else Qt.CheckState.Unchecked)
        if self._working_list_dirty:
            rows = self._working_rows(ids)
            with QSignalBlocker(self.working_projects_list):
                self.working_projects_list.clear()
                for title, ident, name, progress, measured, subtitle in rows:
                    display = title
                    # The embedded row paints its own title. A DisplayRole title
                    # here was painted underneath it, producing overlapping text.
                    item = QListWidgetItem(self.working_projects_list)
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, display)
                    item.setData(ROLE, name)
                    item.setToolTip(name)
                    row_widget = QWidget()
                    row_widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                    row_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    row_layout = QVBoxLayout(row_widget)
                    row_layout.setContentsMargins(6, 3, 6, 3)
                    row_layout.setSpacing(1)
                    label = QLabel(display)
                    label.setObjectName('working_project_name')
                    label.setTextFormat(Qt.TextFormat.PlainText)
                    label.setToolTip(title)
                    label.setWordWrap(False)
                    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    row_layout.addWidget(label)
                    projects, _ = self._working_record_catalog()
                    meta = projects.get(ident)
                    if meta:
                        from business_portfolio.tools.project_workflow import phase_of
                        phase = display_phase(meta, phase_of(meta))
                        due = meta.get('due_date')
                    else:
                        private = next((row for row in self._private_projects if row['id'] == ident), {})
                        phase = PRIVATE_PROJECT_STATES.get(private.get('state'), 'Private project')
                        due = private.get('due_date')
                    info = QLabel(phase + '  ·  ' + ('Due ' + due if due else 'No deadline'))
                    info.setObjectName('working_project_phase')
                    info.setTextFormat(Qt.TextFormat.PlainText)
                    info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    info.setStyleSheet(f'color: {MUTED};')
                    row_layout.addWidget(info)
                    bar = QProgressBar()
                    bar.setAccessibleName('Overall project progress for ' + title)
                    bar.setRange(0, 100)
                    bar.setValue(progress if progress is not None else 0)
                    bar.setFormat(f'{progress}%' if progress is not None else 'Not measured')
                    bar.setToolTip('Measured phase estimate' if measured else 'Phase baseline; detailed estimate unavailable')
                    row_layout.addWidget(bar)
                    item.setSizeHint(row_widget.sizeHint())
                    self.working_projects_list.setItemWidget(item, row_widget)
                self.working_projects_list.resize_project_rows()
            self.working_projects_label.setText(f'Working projects ({len(rows)})')
            self._working_list_dirty = False
        selection = self.workspace_state.get('selection') if self.workspace_state else None
        with QSignalBlocker(self.working_projects_list):
            match = next((self.working_projects_list.item(i) for i in range(self.working_projects_list.count())
                          if self.working_projects_list.item(i).data(ROLE) == selection), None)
            self.working_projects_list.setCurrentItem(match)
        current = self._current_project(selection)
        with QSignalBlocker(self.project_working):
            self.project_working.setVisible(current is not None and self._tree_mode == 'projects')
            self.project_working.setChecked(bool(current and current[2].get('id') in ids))

    def _working_record_catalog(self):
        from business_portfolio.tools.build_browser import parse_project
        if self._working_records is not None:
            return self._working_records
        projects, paths = {}, {}
        for name, directory in self._project_entries:
            if directory or not project_record_leaf(name):
                continue
            try:
                path = context_path(self.repo, name)
                meta, body = parse_project(path.read_text(encoding='utf-8'), name)
                projects[meta['id']] = meta
                paths[meta['id']] = (name, body)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self._working_records = projects, paths
        return self._working_records

    def _working_rows(self, ids):
        from business_portfolio.tools.project_workflow import phase_of
        selection = self.workspace_state['selection'] if self.workspace_state else '.'
        selected_account = account_selection_id(selection)
        selected_private = private_project_id(selection)
        kind = 'finite'
        tags = self.work_platform_filter.text()
        match_all = self.work_match_all.isChecked()
        priority_filter = self.work_priority.currentText() if self.work_priority.currentIndex() else ''
        due_filter = self.work_due.currentIndex()
        status_filter = self.work_status.currentText().casefold() if self.work_status.currentIndex() else ''
        today = time.strftime('%Y-%m-%d', time.gmtime())
        projects, paths = self._working_record_catalog()
        rows = []
        order = {}
        selected_project = next((ident for ident, (path, _) in paths.items() if path == selection), None)
        niche_scope = selection if selection.startswith('business_portfolio/niches/') and not selected_project else None
        selected_receipt = selection.startswith('business_portfolio/completed_projects/') and selection.endswith('.json')
        accounts = {account['id']: account for account in self._account_rows}
        try:
            private_records = [dict(id=row['id'], niche_id=accounts[row['account_id']]['niche_id'],
                                    parent_id=row.get('parent_id') or row['account_id'])
                               for row in self._private_projects
                               if row['state'] != 'complete' and row['account_id'] in accounts]
            hierarchy = FranchiseHierarchy([*projects.values(), *private_records], accounts.values())
        except ValueError:
            hierarchy = None
        scope_id = selected_account or selected_project or selected_private
        scoped = None
        if hierarchy is not None and scope_id:
            children = {}
            for ident, parent in hierarchy.parents.items():
                children.setdefault(parent, []).append(ident)
            descendants = [scope_id]
            for ident in descendants:
                descendants.extend(children.get(ident, ()))
            scoped = set(descendants)
        from .project_lifecycle import read_completions
        completed = read_completions(self.repo)
        completed.extend(self.host.income_accounts.all_completed_projects())

        def add_row(row, status, due='', priority=''):
            # Keep live work ahead of inactive records; within each group show
            # overdue and nearer deadlines first, then the project's priority.
            group = {'working': 0, 'queued': 0, 'waiting': 0, 'blocked': 0,
                     'active': 1, 'planning': 2, 'finished': 3}.get(status, 2)
            deadline_group = 0 if due and due < today and status != 'finished' else 1 if due else 2
            priority_rank = {'P1': 0, 'INTEGRATE': 1, 'P2': 2, 'P3': 3}.get(priority, 4)
            mode = self.work_sort.currentData()
            meta = projects.get(row[1]) or next((p for p in self._private_projects if p['id'] == row[1]), {})
            date_key = int(due.replace('-', '')) if due and re.fullmatch(r'\d{4}-\d{2}-\d{2}', due) else None
            updated = str(meta.get('last_reviewed') or meta.get('updated_at') or '')[:10]
            created = str(meta.get('created_date') or meta.get('created_at') or '')[:10]
            def descending_date(value):
                return -int(value.replace('-', '')) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) else 0
            keys = {'due': (date_key is None, date_key or 0),
                    'due_desc': (date_key is None, -(date_key or 0)),
                    'progress': (row[3] is None, row[3] or 0),
                    'progress_desc': (row[3] is None, -(row[3] or 0)),
                    'priority': (priority_rank,), 'updated': (not updated, descending_date(updated)),
                    'created': (not created, descending_date(created)), 'name': ()}
            order[row[2]] = (*keys.get(mode, keys['due']), row[0].casefold(), row[1])
            rows.append(row)

        def include(record_kind, platforms, status, priority='', due=''):
            deadline = 1 if due and due < today else 2 if due else 3
            return ((not kind or kind == record_kind) and
                    (not status_filter or status_filter == status) and
                    (not priority_filter or priority == priority_filter) and
                    (not due_filter or due_filter == deadline) and
                    _matches_platforms(platforms, tags, match_all))

        for ident, meta in projects.items():
            name, body = paths[ident]
            try:
                phase = phase_of(meta)
                owner = hierarchy.owning_franchise(ident) if hierarchy else account_owner(meta, projects)
            except ValueError:
                continue
            if selected_receipt or (selected_private and scoped is None) or (scoped is not None and ident not in scoped):
                continue
            if scoped is None and selected_account and owner != selected_account:
                continue
            if niche_scope and not name.startswith(niche_scope + '/'):
                continue
            if selected_project and scoped is None:
                ancestor = meta
                while ancestor and ancestor['id'] != selected_project:
                    ancestor = projects.get(ancestor.get('parent_project'))
                if not ancestor:
                    continue
            finished = phase == 'complete'
            status = ('finished' if finished else 'blocked' if meta.get('work_state') == 'blocked'
                      else 'working' if ident in ids or meta.get('work_state') in {'active', 'ready_for_test'} else 'planning')
            managed = self._managed_project_values.get(ident, {})
            if not finished and managed.get('status') in {'working', 'queued', 'waiting', 'blocked'}:
                status = managed['status']
            if status == 'planning' and ident != selected_project and status_filter != status:
                continue
            if finished and ident != selected_project and kind != 'finished' and status_filter != status:
                continue
            due = meta.get('due_date') or ''
            priority = meta.get('priority', '')
            platforms = _project_platforms(meta)
            if not include('finished' if finished else 'finite', platforms, status, priority, due):
                continue
            progress, measured = hierarchy_project_progress(ident, projects, paths, completed)
            parent = projects.get(meta.get('parent_project')) or accounts.get(owner)
            milestone = self._milestone_values.get(ident)
            effort = meta.get('estimated_effort_hours')
            started = managed.get('first_worker_claimed_at')
            started_date = time.strftime('%Y-%m-%d', time.gmtime(started)) if isinstance(started, (int, float)) else ''
            details = [priority, status.title(),
                       'Task: ' + managed['current_task']['title'] if managed.get('current_task') else '',
                       'Worker: ' + managed['worker_id'] if managed.get('worker_id') else '',
                       'Checkpoint: ' + managed['checkpoint'] if managed.get('checkpoint') else '',
                       f'{milestone:g}% of milestone weight verified' if milestone is not None else '',
                       f'~{effort:g} hours estimated' if type(effort) in (int, float) and 0 < effort <= 100000 else '',
                       'Created ' + meta['created_date'] if meta.get('created_date') else '',
                       'First worker claim ' + started_date + ' (UTC)' if started_date else '',
                       'Includes nested projects (equal weight)' if any(child.get('parent_project') == ident for child in (*projects.values(), *completed)) else '',
                       (('Deadline ' if finished else 'Overdue ' if due < today else 'Due ') + due)
                       if due else ('No deadline' if not finished else ''),
                       parent['title'] if parent else '', ', '.join(dict.fromkeys(platforms)),
                       'Updated ' + meta['last_reviewed'] if meta.get('last_reviewed') else '',
                       meta.get('next_action', '') if status == 'blocked' else '']
            add_row((meta['title'], ident, name, progress, measured, ' · '.join(filter(None, details))),
                    status, due, priority)
        if not selected_receipt and (not selected_project or scoped is not None):
            niche_paths = {row[4]: row[0] for row in self._niche_entries}
            for project in self._private_projects:
                if project['state'] == 'complete':
                    continue
                ident, owner = project['id'], project['account_id']
                account = accounts.get(owner)
                if account is None or (scoped is not None and ident not in scoped) or (
                        scoped is None and selected_account and selected_account != owner) or (
                        scoped is None and selected_private and selected_private != ident):
                    continue
                niche_path = niche_paths.get(account['niche_id'], '')
                if niche_scope and not (niche_path == niche_scope or niche_path.startswith(niche_scope + '/')):
                    continue
                state, due = project['state'], project['due_date'] or ''
                status = 'working' if ident in ids else {'planned': 'planning', 'complete': 'finished'}.get(state, 'working')
                draft = self._private_draft_states.get(ident, {})
                draft_state = draft.get('status', '')
                if state != 'complete' and draft_state in {'queued', 'running', 'failed', 'interrupted'}:
                    status = {'queued': 'queued', 'running': 'working', 'failed': 'blocked',
                              'interrupted': 'blocked'}[draft_state]
                if ident != selected_private and status not in {'working', 'queued', 'waiting', 'blocked'} and status_filter != status and not (
                        status == 'finished' and kind == 'finished'):
                    continue
                finished = state == 'complete'
                if include('finished' if finished else 'finite', project['platform_tags'], status, due=due):
                    details = [PRIVATE_PROJECT_STATES[state], account['title']]
                    if draft_state:
                        details.append('Private draft: ' + draft_state.title())
                        details.append('Draft updated ' + draft['updated_at'][:10])
                    if due:
                        details.append(('Deadline ' if finished else 'Overdue ' if due < today else 'Due ') + due)
                    estimate = project['progress_percent']
                    add_row((project['title'], ident, 'private-project:' + ident, 100 if finished else estimate,
                             finished or estimate is not None, ' · '.join(details)), status, due)
            for ident, account in accounts.items():
                if selected_private and scoped is None:
                    continue
                if scoped is not None and ident not in scoped:
                    continue
                if scoped is None and selected_account and ident != selected_account:
                    continue
                niche_path = niche_paths.get(account['niche_id'], '')
                if not niche_path or (niche_scope and niche_path != niche_scope and not niche_path.startswith(niche_scope + '/')):
                    continue
                if (kind == 'account' or ident in ids or ident == selected_account or status_filter == account['status']
                        or (not kind and not status_filter and account['status'] == 'active')) and include(
                        'account', account['platforms'], account['status']):
                    add_row((account['title'], ident, ident.replace('-', ':', 1), None, False,
                             account['status'].title() + ' franchise' + (' · ' + ', '.join(account['platforms']) if account['platforms'] else '')),
                            account['status'])
        if selected_receipt or kind == 'finished' or status_filter == 'finished':
            # Completion receipts survive source removal. Resolve their saved
            # ancestry separately, since they are no longer in the live tree.
            ancestry = {row['id']: row.get('parent_id', row.get('parent_project') or row.get('account_id'))
                        for row in (*completed, *projects.values(), *self._private_projects, *accounts.values())}
            niche_paths = {row[4]: row[0] for row in self._niche_entries}

            def in_receipt_scope(receipt):
                if selected_receipt:
                    return True
                if scope_id:
                    current, visited = receipt['id'], set()
                    while current and current not in visited:
                        if current == scope_id:
                            return True
                        visited.add(current)
                        current = ancestry.get(current)
                    return False
                if niche_scope:
                    niche = niche_paths.get(receipt.get('niche_id'))
                    if not niche and receipt.get('niche_path'):
                        niche = 'business_portfolio/niches/' + str(receipt['niche_path']).strip('/')
                    # Older receipts did not save niche metadata. Their source
                    # path still identifies the niche without reading deleted files.
                    source = niche or receipt.get('source_project', '')
                    return source == niche_scope or source.startswith(niche_scope + '/')
                return True

            for name, directory in self._completed_entries:
                if (directory or (selected_receipt and name != selection) or
                        (not selected_receipt and PurePosixPath(name).stem in projects)):
                    continue
                try:
                    receipt = json.loads(context_path(self.repo, name).read_text(encoding='utf-8'))
                    if not in_receipt_scope(receipt):
                        continue
                    due, priority = receipt.get('due_date') or '', receipt.get('priority') or ''
                    if include('finished', _project_platforms(receipt), 'finished', priority, due):
                        details = [priority, 'Finished ' + receipt['completed_at'][:10],
                                   'Deadline ' + due if due else '',
                                   ', '.join(dict.fromkeys(_project_platforms(receipt)))]
                        add_row((receipt['title'], receipt['id'], name, 100, True,
                                 ' · '.join(filter(None, details))), 'finished', due, priority)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        return sorted(rows, key=lambda row: order[row[2]])

    def _set_project_working(self, enabled):
        current = self._current_project()
        if not current:
            return
        try:
            self.host.workspaces.set_project_working(current[2]['id'], bool(enabled))
            self._sync_working_projects()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText('Could not update working project: ' + str(error)[:400])
            self.notice.show()
            self._sync_working_projects()

    def _open_working_project(self, item):
        selection = item.data(ROLE)
        if self.select(selection):
            self.reveal_selected_project()
            target = self.tree.currentItem()
            if target is None or target.data(0, ROLE) != selection or target.isHidden():
                self.tree_type_filter.setCurrentIndex(0)
                self.tree_visibility['finite'].setChecked(True)
                self.tree_platform_filter.clear()
                self._apply_tree_filters()
                self._focus_tree(selection)

    def _refresh_prompt_menu(self, selection=None):
        """Offer research on a project, and creation tools on a niche."""
        selection = selection if selection is not None else (
            self.workspace_state.get('selection') if self.workspace_state else '')
        current = self._current_project(selection) if self._tree_mode == 'projects' else None
        with QSignalBlocker(self.project_working):
            self.project_working.setVisible(current is not None)
            self.project_working.setChecked(bool(current and current[2].get('id') in (self._working_project_ids or set())))
        niche = (self._selected_niche(selection)
                 if not current and self._tree_mode in {'projects', 'niches'} else None)
        account_id = account_selection_id(selection)
        key = ('project', selection, current[3]) if current else (
            ('niche', selection) if niche else ('account', selection) if account_id else ('none', selection))
        self.niche_tools.setVisible(bool(niche))
        self.new_project.setVisible(bool(niche and self._is_subniche(selection)))
        self.new_niche.hide()
        self.delete_niche.hide()
        self.niche_accounts.setVisible(bool(niche or account_id))
        self.schedule_reviews.setVisible(bool(account_id))
        self.new_account.setVisible(bool((niche and self._is_subniche(selection)) or account_id))
        self.new_account.setText('Create Subfranchise' if account_id else 'Create Franchise')
        active = current is not None and current[3] != 'complete'
        private_id = private_project_id(selection)
        private_active = any(row['id'] == private_id and row['state'] != 'complete'
                             for row in self._private_projects)
        self.creation_fields.setVisible(bool((niche and self._is_subniche(selection)) or account_id or active or private_active))
        self.private_creation_actions.setVisible(private_active)
        if getattr(self, '_creation_field_scope', None) != selection:
            self._creation_field_scope = selection
            self.creation_name.clear()
            self.creation_idea.clear()
        self.project_planning.setVisible(active)
        self.continuing_project.setVisible(bool(active and current[2].get('parent_project')))
        self.continuing_project.setChecked(bool(current and current[2].get('continues_after_parent')))
        self.edit_project_platforms.setVisible(active)
        self.edit_project_priority.setVisible(active)
        self.edit_project_effort.setVisible(active)
        self.move_project_button.setVisible(active)
        if active:
            priority = current[2].get('priority')
            self.edit_project_priority.setText(f'Priority {priority}…' if priority else 'Edit priority…')
            due = current[2].get('due_date')
            effort = current[2].get('estimated_effort_hours')
            effort_text = (f' · ~{effort:g} hours estimated' if type(effort) in (int, float)
                           and 0 < effort <= 100000 else '')
            self.deadline_label.setText(('Due ' + due + ' (UTC)' if due else 'No deadline set') + effort_text)
            history = current[2].get('deadline_history')
            changes = []
            if isinstance(history, list):
                for entry in history[-10:]:
                    if isinstance(entry, dict):
                        changes.append(f"{entry.get('changed_at', 'Unknown time')}: "
                                       f"{entry.get('previous_due_date') or 'No deadline'} → {entry.get('due_date', 'Unknown')}")
            self.deadline_label.setToolTip(html.escape('Deadline revisions (UTC):\n' + '\n'.join(changes)) if changes else '')
        rationale = re.search(r'(?m)^## Deadline planning rationale\s*\n(.*?)(?=^## |\Z)', current[1], re.S) if active else None
        rationale_text = rationale.group(1).strip()[:1200] if rationale else ''
        original_due = current[2].get('original_discovery_due_date') if active else None
        date_context = f' for {original_due} UTC' if isinstance(original_due, str) else ''
        self.deadline_rationale.setText('Original discovery deadline basis' + date_context + ' (unverified): ' + rationale_text)
        self.deadline_rationale.setVisible(bool(rationale_text))
        self.research_tools.setVisible(active)
        research = active and current[3] == 'working_phase_1'
        self.research_budget.setVisible(bool(active))
        self.budget_label.setVisible(bool(active))
        self.paste_project.setVisible(bool(research))
        if key == self._prompt_menu_state:
            return
        self._prompt_menu_state = key
        self._refresh_account_controls(account_id)
        if niche:
            self._refresh_income_accounts(selection)
        elif account_id:
            self._refresh_income_accounts(selection)
        self.prompt_menu.clear()
        if not active:
            return
        phase = current[3]
        choices = {
            'working_phase_1': ('Copy research prompt', (
                ('Phase 1a · Research a product for this niche', 'research'),
                ('Phase 1a · Research my existing idea', 'idea'),
                ('Phase 1b · Verify all research', 'recheck'))),
            'working_phase_2': ('Copy build prompt', (('Build and test the project · /goal', 'phase2'),)),
            'working_phase_3': ('Copy release prompt', (('Release the project · /goal', 'phase3'),)),
            'working_phase_4': ('Copy marketing prompt', (('Carry out the marketing plan · /goal', 'phase4'),)),
        }
        if income_model(current[2]) != PRODUCT:
            choices.update({
                'working_phase_1': ('Copy research prompt', (
                    ('Phase 1a · Research an income opportunity', 'research'),
                    ('Phase 1a · Research my existing idea', 'idea'),
                    ('Phase 1b · Verify all research', 'recheck'))),
                'working_phase_2': ('Copy preparation prompt', (('Prepare and verify the opportunity · /goal', 'phase2'),)),
                'working_phase_3': ('Copy execution prompt', (('Execute the approved plan · /goal', 'phase3'),)),
                'working_phase_4': ('Copy optimization prompt', (('Carry out initial optimization and monitoring · /goal', 'phase4'),)),
            })
        label, options = choices[phase]
        self.copy_prompt.setText(label)
        self.copy_prompt.setAccessibleName(label)
        for title, option in options:
            self.prompt_menu.addAction(title, lambda checked=False, chosen=option: self._copy_megaprompt(chosen))

    def _refresh_integrated_research(self):
        selection = self.workspace_state['selection'] if self.workspace_state else ''
        prompt_state = self._prompt_menu_state or ()
        selected_account = account_selection_id(selection)
        discovery = selection in {'.', 'business_portfolio', 'business_portfolio/niches'} or (
            prompt_state[:1] == ('niche',)) or bool(selected_account)
        visible = self._tree_mode == 'projects' and (project_record_leaf(selection) or discovery)
        if not visible:
            self.integrated_research.hide()
            return
        job = self.host.research.latest(selection)
        is_research = discovery or prompt_state[-1:] == ('working_phase_1',)
        self.integrated_research.setVisible(bool(job or is_research))
        status = job['status'] if job else ''
        live = status in {'queued', 'running'}
        self.discovery_settings.setVisible(discovery and not live)
        if discovery and not live:
            for widget, value in ((self.discovery_budget, self.research_budget.text()),
                                  (self.discovery_days, self.project_days.text())):
                if widget.text() != value:
                    with QSignalBlocker(widget):
                        widget.setText(value)
        self.start_research.setText('Research My Idea' if selected_account else
                                    'Research' if discovery else 'Start integrated research')
        self.start_research.setVisible(is_research and not live)
        self.manage_account_research.setVisible(bool(selected_account) and not live)
        self.resume_research.setVisible(is_research and status in {'failed', 'interrupted'})
        self.stop_research.setVisible(live)
        self.research_status.setVisible(bool(job))
        if job:
            stage = 'Save local records' if job['stage'] == 'apply' else f"Phase {job['stage']}"
            activity = ' · ' + job['activity'] if live and job.get('activity') else ''
            self.research_status.setText(f"{status.title()} · {stage} · {job['detail']}{activity}")
        report = (job['progress'] or job['report'] or job['draft'] or '') if job else ''
        self.research_report.setVisible(bool(report))
        if self.research_report.toPlainText() != report:
            self.research_report.setPlainText(report)

    def _research_control(self, action):
        try:
            operation = self.host.research.resume if action == 'resume' else self.host.research.stop
            operation(self.workspace_state['selection'])
            self._refresh_integrated_research()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _start_integrated_research(self):
        selection = self.workspace_state['selection']
        instructions, accepted = self._ask_idea(optional=True)
        if not accepted:
            return
        if self.workspace_state['selection'] != selection:
            self.notice.setText('The selection changed while entering research instructions. Start again from the intended record.')
            self.notice.show()
            return
        if account_selection_id(selection):
            self._queue_management_evidence(instructions)
            return
        self._launch_integrated_research(instructions)

    def _manage_account(self):
        self._queue_management_evidence('')

    def _queue_management_evidence(self, instructions):
        from .management_evidence import build_evidence

        selection = self.workspace_state['selection']
        account = account_selection_id(selection)
        if not account or self._management_evidence_future is not None:
            return
        self.manage_account_research.setEnabled(False)
        self._management_evidence_instructions = instructions
        self._management_evidence_future = (selection, self._pool.submit(build_evidence, self.host, account))

    def _finish_management_evidence(self):
        if self._management_evidence_future is None:
            return
        selection, future = self._management_evidence_future
        if not future.done():
            return
        instructions = self._management_evidence_instructions
        self._management_evidence_future = None
        self.manage_account_research.setEnabled(True)
        if self.workspace_state['selection'] != selection:
            return
        try:
            evidence = future.result()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()
            return
        approved = self._review_management_evidence(evidence)
        if approved is not None and self.workspace_state['selection'] == selection:
            self._launch_integrated_research(instructions, reviewed_evidence=approved)

    def _review_management_evidence(self, evidence):
        dialog = QDialog(self)
        dialog.setWindowTitle('Review franchise context')
        dialog.resize(520, 320)
        layout = QVBoxLayout(dialog)
        text = QLabel('Select the franchise summaries to share with Codex for this review. '
                      'Leave all boxes clear to use public research only.')
        text.setWordWrap(True)
        layout.addWidget(text)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        sections = QWidget()
        section_layout = QVBoxLayout(sections)
        scroll.setWidget(sections)
        layout.addWidget(scroll, 1)
        choices = {}
        titles = {'profile': 'Franchise profile (name, purpose, status and platform tags)',
                  'history': 'Completed work', 'commitments': 'Private workload counts',
                  'content': 'Content performance', 'finances': 'Financial indicators',
                  'notes': 'Private franchise notes (text will be sent to Codex)',
                  'completed_work': 'Completed project descriptions (text will be sent to Codex)',
                  'open_work': 'Private project titles and due dates (text will be sent to Codex)',
                  'subfranchises': 'Subfranchise names and statuses (text will be sent to Codex)'}
        for section, values in evidence.items():
            choice = choices[section] = QCheckBox(titles.get(section, section.replace('_', ' ').title()))
            section_layout.addWidget(choice)
            lines = []
            for key, value in values.items():
                if type(value) is bool:
                    value = 'Yes' if value else 'No'
                elif isinstance(value, list):
                    if section == 'notes':
                        value = '\n'.join(f"{item['category']}: {item['text']}" for item in value)
                    elif section == 'completed_work':
                        value = '\n'.join(f"{item['id']} · {item['title']}: {item['description']}" for item in value)
                    elif section == 'open_work':
                        value = '\n'.join(f"{item['title']} · {item['state']} · due {item['due'] or 'not recorded'}"
                                          for item in value)
                    elif section == 'subfranchises':
                        value = '\n'.join(f"{item['title']} · {item['status']}" for item in value)
                    else:
                        value = ', '.join(value)
                    value = value or 'None recorded'
                lines.append(f"{key.replace('_', ' ').capitalize()}  {value}")
            details = QLabel('\n'.join(lines))
            details.setTextFormat(Qt.TextFormat.PlainText)
            details.setWordWrap(True)
            section_layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Start research')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                return {section: evidence[section] for section, choice in choices.items() if choice.isChecked()}
            return None
        finally:
            dialog.deleteLater()

    def _launch_integrated_research(self, instructions, *, reviewed_evidence=None):
        try:
            selection = self.workspace_state['selection']
            settings = dict(instructions=instructions, budget=self.research_budget.text().strip(),
                            days=int(self.project_days.text().strip()))
            ident = account_selection_id(selection)
            if ident:
                account = self.host.income_accounts.get(ident)
                niche = next((row[0] for row in self._niche_entries if account and row[4] == account['niche_id']), None)
                if not niche:
                    raise ValueError('The selected franchise has no active niche.')
                if reviewed_evidence:
                    settings['reviewed_evidence'] = reviewed_evidence
                self.host.research.start_account(selection, niche, **settings)
            elif project_record_leaf(selection):
                self.host.research.start_project(selection, **settings)
            else:
                self.host.research.start_discovery(selection, **settings)
            self._refresh_integrated_research()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _ask_idea(self, *, optional=False):
        dialog = QDialog(self)
        dialog.setWindowTitle('Start integrated research' if optional else 'Research my idea')
        dialog.resize(560, 360)
        layout = QVBoxLayout(dialog)
        label = QLabel('Optional public research instructions. Leave blank to discover opportunities.'
                       if optional else 'Describe your income opportunity or product idea:')
        layout.addWidget(label)
        text = QPlainTextEdit()
        text.setAccessibleName('Product idea')
        text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        text.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        label.setBuddy(text)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        return text.toPlainText(), accepted

    def _copy_megaprompt(self, option):
        config = PROMPTS.get(option)
        current = self._current_project()
        if config is None:
            return
        phase, filename, description = config
        if current is None or current[3] != phase:
            self.notice.setText('Select a project in the matching phase before copying its prompt.')
            self.notice.show()
            return
        _, raw, meta, _ = current
        try:
            prompt = (self.repo / filename).read_text(encoding='utf-8')
            if not prompt.strip():
                raise ValueError('The prompt template is empty.')
            days_text = self.project_days.text().strip()
            if not re.fullmatch(r'[1-9][0-9]{0,5}', days_text):
                raise ValueError('Enter a project day limit of at least 1 whole day.')
            days = int(days_text)
            budget = self.research_budget.text().strip()
            if not re.fullmatch(r'\d+(?:\.\d{1,2})?', budget):
                raise ValueError('Enter a valid non-negative planning budget in CAD.')
            prompt = configure_project_day_limit(prompt, days)
            selection = self.workspace_state['selection']
            if phase in {'working_phase_2', 'working_phase_3', 'working_phase_4'}:
                if not prompt.startswith('/goal '):
                    raise ValueError('The execution prompt must start with /goal.')
                prompt += ('\n\nSelected canonical project: ' + selection +
                           '\nStable project ID: ' + meta['id'] +
                           '\nINCOME_MODEL: ' + income_model(meta) +
                           '\nPlanning budget ceiling (CAD): ' + budget +
                           '. Apply any lower existing budget or spending authorization; this planning ceiling does not authorize spending.' +
                           '\nTotal project day limit across all four phases: ' + days_text + ' calendar days.' +
                           '\nWhen asked to open Portfolio Manager, pass this project ID or canonical project path to portfolio_open, together with this chat’s reconnect key.' +
                           '\nRead the complete current file and its sibling work/ before starting.\n')
            else:
                idea = ''
                if option == 'idea':
                    idea, accepted = self._ask_idea()
                    if not accepted:
                        return
                    if not idea.strip():
                        raise ValueError('Enter the idea to include in the research prompt.')
                from .project_update import snapshot_sha256
                niche = self._selected_niche('business_portfolio/niches/' + meta['niche_path']) or meta['niche_path']
                # The complete record is intentionally read from disk; previews may be shorter.
                fence = '`' * (max([len(t) for t in re.findall(r'`+', raw)] + [4]) + 1)
                prompt += ('\n\n## Selected project context\nBUSINESS_NICHE: ' + niche +
                           '\nINCOME_MODEL: ' + income_model(meta) +
                           '\nBUDGET_CEILING_CAD: ' + budget +
                           '\nTOTAL_PROJECT_WINDOW: Up to ' + days_text + ' calendar days across all four phases.\n'
                           'Use this current owner-selected limit for delivery_window_days even if the record below contains an older limit; preserve historical facts.\n'
                           'CANONICAL_PROJECT_PATH: ' + selection +
                           '\nBASE_SHA256: ' + snapshot_sha256(raw) +
                           '\nKeep the ID, niche and current project_phase exactly as supplied. '
                           'Return complete copyable text for Paste project text; Phase 1a stays in chat; Phase 1b returns the final record for verified automatic import.\n')
                if idea:
                    prompt += '\nPROJECT_IDEA:\n' + idea.strip() + '\n'
                prompt += ('\n## Complete current project record\n' + fence + 'markdown\n' +
                           raw + '\n' + fence + '\n')
            QApplication.clipboard().setText(prompt)
            self.notice.setText(description + ' prompt copied.')
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as error:
            self.notice.setText('Could not copy prompt: ' + str(error)[:400])
        self.notice.show()

    def _refresh_after_edit(self, selection):
        self._prompt_menu_state = None
        self._preview_signature = None
        self._entry_future = self._pool.submit(self._load_navigation_entries, self.repo)
        self._entries_ready = False
        if self.select(selection):
            self._preview(selection)
        else:
            self._preview(self.workspace_state['selection'])

    def _set_continuing_project(self, checked):
        current = self._current_project()
        if not current or self._project_field_edit is not None:
            self.continuing_project.setChecked(bool(current and current[2].get('continues_after_parent')))
            return
        from .project_management import set_continuing_project
        path = current[0]
        try:
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            self._project_field_edit = self._creation_pool.submit(
                set_continuing_project, self.repo, path, checked, expected_sha256=expected)
        except OSError as error:
            self.continuing_project.setChecked(bool(current[2].get('continues_after_parent')))
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _edit_project_deadline(self):
        current = self._current_project()
        if not current or self._project_field_edit is not None:
            return
        path, _, meta, _ = current
        try:
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            due, accepted = QInputDialog.getText(self, 'Edit deadline', 'Due date in UTC (YYYY-MM-DD):',
                                                 text=meta.get('due_date', ''))
            if accepted:
                from .project_management import set_project_deadline
                self._project_field_edit = self._creation_pool.submit(set_project_deadline, self.repo, path, due.strip(),
                                                                  expected_sha256=expected)
                self.edit_deadline.setEnabled(False)
        except OSError as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _edit_project_tags(self):
        current = self._current_project()
        if not current or self._project_field_edit is not None:
            return
        path, _, meta, _ = current
        try:
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            value, accepted = QInputDialog.getText(self, 'Project platform tags', 'Comma-separated platform tags:',
                                                   text=', '.join(meta.get('platform_tags', [])))
            if accepted:
                from .project_management import set_project_platform_tags
                tags = [tag.strip() for tag in value.split(',') if tag.strip()]
                self._project_field_edit = self._creation_pool.submit(set_project_platform_tags, self.repo, path, tags,
                                                                  expected_sha256=expected)
                self.edit_project_platforms.setEnabled(False)
        except OSError as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _edit_effort(self):
        current = self._current_project()
        if not current or self._project_field_edit is not None:
            return
        path, _, meta, _ = current
        try:
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            previous = meta.get('estimated_effort_hours')
            value, accepted = QInputDialog.getText(self, 'Estimated project effort',
                'Estimated total hours (leave blank if unknown):', text=str(previous) if previous is not None else '')
            if accepted:
                from .project_management import set_project_effort
                self._project_field_edit = self._creation_pool.submit(set_project_effort, self.repo, path, value.strip(),
                                                                       expected_sha256=expected)
                self.edit_project_effort.setEnabled(False)
        except OSError as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _edit_priority(self):
        from business_portfolio.tools.build_browser import parse_project
        from .project_management import set_project_priority

        current = self._current_project()
        if not current or self._project_field_edit is not None:
            return
        path = current[0]
        choices = ['P1', 'INTEGRATE', 'P2', 'P3', 'BUNDLE', 'DEFER', 'PRESERVE']
        try:
            snapshot = path.read_bytes()
            meta, _ = parse_project(snapshot.decode('utf-8'), str(path))
            existing = meta.get('priority')
            priority, accepted = QInputDialog.getItem(self, 'Project priority', 'Priority used in the project queue:',
                                                      choices, choices.index(existing) if existing in choices else 2, False)
            if accepted and priority != existing:
                self._project_field_edit = self._creation_pool.submit(
                    set_project_priority, self.repo, path, priority,
                    expected_sha256=hashlib.sha256(snapshot).hexdigest())
                self.edit_project_priority.setEnabled(False)
        except (ValueError, OSError) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _edit_account_tags(self):
        ident = self.account_choice.currentData()
        if not ident:
            return
        try:
            accounts = self.host.income_accounts
            previous = accounts.get(ident)['platforms']
            value, accepted = QInputDialog.getText(self, 'Franchise platform tags', 'Comma-separated platform tags:',
                                                   text=', '.join(previous))
            if accepted:
                accounts.update_platforms(ident, [tag.strip() for tag in value.split(',') if tag.strip()],
                                          expected=previous)
                self._show_income_account()
                self._sync_account_tree()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _edit_account_status(self):
        ident = self.account_choice.currentData()
        if not ident:
            return
        try:
            accounts = self.host.income_accounts
            current = accounts.get(ident)
            if not current:
                raise ValueError('The selected franchise is unavailable.')
            from .accounts import ACCOUNT_STATUSES
            labels = [status.replace('_', ' ').title() for status in ACCOUNT_STATUSES]
            selected, accepted = QInputDialog.getItem(self, 'Change franchise status',
                'Status (this does not authorize external actions):', labels,
                ACCOUNT_STATUSES.index(current['status']), False)
            if accepted and self.account_choice.currentData() == ident:
                status = ACCOUNT_STATUSES[labels.index(selected)]
                if accounts.update_status(ident, status, expected=current['status']):
                    self._sync_account_tree()
                    self._refresh_income_accounts(self.workspace_state['selection'])
                    self._show_income_account()
                    self._refresh_work_filter()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _refresh_income_accounts(self, selection):
        from .project_management import _niche
        account_id = account_selection_id(selection)
        if account_id:
            account = self.host.income_accounts.get(account_id)
            rows = [account] if account else []
        else:
            _, niche = _niche(self.repo, selection)
            rows = self.host.income_accounts.list(niche['id'])
        self.account_choice.clear()
        if not rows:
            self.account_choice.addItem('No franchises')
        for row in rows:
            self.account_choice.addItem(f"{row['title']} · {row['status']}", row['id'])

    def _sync_account_tree(self):
        rows = self.host.income_accounts.list()
        private = self.host.private_projects.list()
        draft_states = self.host.private_drafts.summaries()
        self.private_project_panel.refresh_source()
        if draft_states != self._private_draft_states:
            self._private_draft_states = draft_states
            self._working_list_dirty = True
        completion_revision = self.host.income_accounts.completion_revision()
        completed_changed = completion_revision != self._account_completion_revision
        if completed_changed:
            self._account_completions = self.host.income_accounts.completion_records()
            self._account_completion_revision = completion_revision
        records_changed = rows != self._account_rows or private != self._private_projects or completed_changed
        if records_changed:
            self._account_rows = rows
            self._private_projects = private
            self._working_list_dirty = True
            if self._entries_ready and self._tree_mode == 'projects' and not self._search_view:
                self._root_node()
                self._focus_tree(self.workspace_state['selection'])
        selected = account_selection_id(self.workspace_state.get('selection', '')) if self.workspace_state else None
        account = next((row for row in rows if row['id'] == selected), None)
        if account is not None:
            revision = (selected, account, self.host.income_accounts.history_revision(selected))
            if records_changed or revision != self._account_overview_revision:
                index = self.account_choice.findData(selected)
                if index >= 0:
                    self.account_choice.setItemText(index, f"{account['title']} · {account['status']}")
                self._show_income_account()
                self._set_workspace_label(account['title'])

    def _relocation_choices(self, niche, ident):
        projects, _ = self._working_record_catalog()
        choices = {'Niche root': None}
        choices.update({f"{row['title']} ({row['id']})": row['id']
                        for row in self.host.income_accounts.list(niche) if row['id'] != ident})
        from business_portfolio.tools.project_workflow import phase_of
        choices.update({f"{row['title']} ({row['id']})": row['id'] for row in projects.values()
                        if row['id'] != ident and row['niche_id'] == niche and phase_of(row) != 'complete'})
        return choices

    def _move_project(self):
        current = self._current_project()
        if not current or current[3] == 'complete' or self._project_field_edit is not None:
            return
        path, _, meta, _ = current
        selection = self.workspace_state['selection']
        try:
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()
            return
        choices = self._relocation_choices(meta['niche_id'], meta['id'])
        choice, accepted = QInputDialog.getItem(self, 'Move Project', 'New parent', list(choices), editable=False)
        if not accepted or self.workspace_state['selection'] != selection:
            return
        from .project_management import move_project
        self._project_field_edit = self._creation_pool.submit(
            move_project, self.repo, path, choices[choice],
            accounts=self.host.income_accounts, expected_sha256=expected)

    def _move_franchise(self):
        accounts = self.host.income_accounts
        ident = self.account_choice.currentData()
        account = accounts.get(ident) if ident else None
        if not account:
            return
        choices = self._relocation_choices(account['niche_id'], ident)
        choice, accepted = QInputDialog.getItem(self, 'Move Franchise', 'New parent', list(choices), editable=False)
        if not accepted or self.account_choice.currentData() != ident:
            return
        try:
            if accounts.move(ident, choices[choice], expected_parent=account['parent_id']):
                self._sync_account_tree()
                self._refresh_work_filter()
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _open_private_project(self, ident):
        self._sync_account_tree()
        self.select('private-project:' + ident)

    def _refresh_private_project(self):
        self._sync_account_tree()
        self._preview(self.workspace_state['selection'])

    def _show_income_account(self):
        ident = self.account_choice.currentData()
        account = self.host.income_accounts.get(ident) if ident else None
        self.account_history.setVisible(account is not None)
        self.edit_account_platforms.setEnabled(account is not None)
        self.edit_account_status.setEnabled(account is not None)
        self.move_franchise.setEnabled(account is not None)
        self.account_notes.setEnabled(account is not None and self.host.account_notes.available)
        self.completed_private.setEnabled(account is not None and self.host.private_projects.available)
        if account is None:
            return
        self._account_overview_revision = (ident, account, self.host.income_accounts.history_revision(ident))
        lines = [account['title'], 'Status: ' + account['status']]
        if account['purpose']:
            lines.append(account['purpose'])
        if account['platforms']:
            lines.append('Platform tags: ' + ', '.join(account['platforms']))
        for event in self.host.income_accounts.status_history(ident):
            previous = str(event.get('previous_status', 'unknown')).replace('_', ' ').title()
            status = str(event.get('status', 'unknown')).replace('_', ' ').title()
            lines.append(f"Status changed: {previous} → {status} · {event.get('changed_at', 'time unknown')}")
        completed = self.host.income_accounts.completed_projects(ident)
        for project in completed:
            lines.extend(('', project['title'] + ' · ' + project['completed_at'], project['description']))
            for field in ('sale_links', 'marketing_links', 'other_links'):
                lines.extend(project.get(field, ()))
            # The full completed record is retained in account history, including
            # decisions and evidence that do not fit in the short description.
            project_id = project.get('id', '')
            if isinstance(project_id, str) and re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id):
                retained = self.host.repo / 'business_portfolio' / '.local' / 'account_completions' / project_id / 'original' / 'work'
                if retained.is_dir() and not retained.is_symlink():
                    lines.append('Retained project files: ' + str(retained))
            record = project.get('completed_record')
            if isinstance(record, str) and record:
                lines.extend(('', 'Completed project record:', record))
        for project in self.host.income_accounts.completed_private_projects(ident):
            lines.extend(('', 'Completed private project: ' + project['title'], project['notes']))
        self.account_history.setPlainText('\n'.join(lines))
        if hasattr(self, 'franchise_overview'):
            overview = [f"<h2>{html.escape(account['title'])}</h2>",
                        '<p><b>' + html.escape(account['status'].title()) + '</b>' +
                        (' · ' + html.escape(', '.join(account['platforms'])) if account['platforms'] else '') + '</p>',
                        '<p>' + html.escape(account['purpose'] or 'Add the purpose and strategy in franchise notes.').replace('\n', '<br>') + '</p>',
                        '<h3>Next actions</h3><p>Research an idea, check incoming communications, or ask the manager to evaluate the next best move. '
                        'Create subprojects and subfranchises to organize the work.</p>',
                        '<h3>Completed work</h3>']
            outcomes = sorted(completed + self.host.income_accounts.completed_private_projects(ident),
                              key=lambda row: (str(row.get('completed_at', '')), str(row.get('id', ''))), reverse=True)
            if not outcomes:
                overview.append('<p>No completed work yet. Verified project results will be preserved here.</p>')
            for project in outcomes[:15]:
                overview.append('<p><b>' + html.escape(project.get('title', project.get('id', 'Project'))) +
                                '</b><br>' + html.escape(str(project.get('description') or project.get('notes', ''))[:900]).replace('\n', '<br>') + '</p>')
            overview.append('<p>Full retained history, private notes, deadlines and settings are available under <b>Create and settings</b>.</p>')
            overview = overview[:-1]
            overview.append('<h3>Important links</h3>')
            links = list(dict.fromkeys(url for project in outcomes for key in ('sale_links', 'marketing_links', 'other_links')
                                       for url in project.get(key, ()) if isinstance(url, str) and
                                       url.startswith(('https://', 'http://'))))
            overview.extend('<p><a href="' + html.escape(url, quote=True) + '">' + html.escape(url) + '</a></p>'
                            for url in links)
            if not links:
                overview.append('<p>No links recorded.</p>')
            self.franchise_status.setHtml(''.join(overview))
            self.franchise_overview.setHtml(
                '<h2>' + html.escape(account['title']) + '</h2><h3>Description & purpose</h3><p>' +
                html.escape(account['purpose'] or 'Not recorded').replace('\n', '<br>') +
                '</p><h3>Platforms</h3><p>' + html.escape(', '.join(account['platforms']) or 'Not recorded') + '</p>')

    def _open_account_notes(self):
        account = self.account_choice.currentData()
        if account:
            from .account_notes_dialog import AccountNotesDialog
            dialog = AccountNotesDialog(self, self.host.account_notes, account)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()

    def _open_completed_account_files(self):
        account = self.account_choice.currentData()
        if not account:
            return
        choices = []
        base = self.host.repo / 'business_portfolio' / '.local' / 'account_completions'
        for project in self.host.income_accounts.completed_projects(account):
            project_id = project.get('id', '')
            if not isinstance(project_id, str) or not re.fullmatch(r'[A-Z][A-Z0-9_-]*-[0-9]{3,}', project_id):
                continue
            folder = base / project_id / 'original' / 'work'
            if folder.is_dir() and folder.resolve().is_relative_to(base.resolve()):
                choices.append((f"{project_id} · {project.get('title', project_id)}", folder))
        if not choices:
            self.notice.setText('No retained files are available for this franchise.')
            return
        selected, accepted = QInputDialog.getItem(self, 'Completed project files', 'Choose a project:',
                                                   [name for name, _ in choices], 0, False)
        if accepted:
            folder = next(path for name, path in choices if name == selected)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self.notice.setText('Could not open the retained project folder.')

    def _open_completed_private_project(self):
        account = self.account_choice.currentData()
        if not account:
            return
        projects = self.host.income_accounts.completed_private_projects(account)
        if not projects:
            self.notice.setText('No completed private projects are available for this franchise.')
            return
        labels = [f"{index}. {project['title']}" for index, project in enumerate(projects, 1)]
        selected, accepted = QInputDialog.getItem(self, 'Completed private projects',
                                                   'Choose a retained project to inspect or reopen:', labels, 0, False)
        if accepted and self.account_choice.currentData() == account:
            self._open_private_project(projects[labels.index(selected)]['id'])

    def _edit_schedules(self):
        from .schedule_dialog import ScheduleDialog

        ident = account_selection_id(self.workspace_state['selection'])
        if ident:
            dialog = ScheduleDialog(self, self.host.schedules, ident)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()

    def _job_search_niche(self, account_id):
        if not account_id or self.host.applications.is_employment_account(account_id):
            return None
        return self._account_niche_in(account_id, {EMPLOYMENT_NICHE})

    def _account_niche_in(self, ident, paths):
        account = self.host.income_accounts.get(ident) if ident else None
        if not account:
            return None
        prefixes = ['business_portfolio/niches/' + path for path in paths]
        return next((row[0] for row in self._niche_entries if row[4] == account['niche_id']
                     and any(row[0] == prefix or row[0].startswith(prefix + '/') for prefix in prefixes)), None)

    def _refresh_account_controls(self, account_id):
        self.job_applications.setVisible(bool(self.host.applications.available and self._job_search_niche(account_id)))
        self.contract_opportunities.setVisible(bool(self.host.contracts.available and
                                                    self._account_niche_in(account_id, CONTRACT_NICHES)))
        self.content_history.setVisible(bool(self.host.content_history.available and
                                             self._account_niche_in(account_id, {CONTENT_PATH})))

    def _open_content_history(self):
        from .content_dialog import ContentDialog

        selection = self.workspace_state['selection']
        account = account_selection_id(selection)
        niche = self._account_niche_in(account, {CONTENT_PATH})
        if not niche:
            return
        dialog = ContentDialog(self, self.host.content_history, account)

        def research():
            self._research_account_report(selection, niche, dialog,
                'Review this content channel using public evidence. Research audience, competitors, trends, original content '
                'opportunities, retention, cross-platform distribution, collaborations, sponsorship, and relevant product promotion. '
                'Check current monetization and disclosure requirements without inferring the account is monetized. '
                'Recommend measurable production and review steps with direct evidence and costs. Avoid artificial engagement, '
                'impersonation, and publication, account, or outreach actions.')

        def finances():
            if self.workspace_state['selection'] == selection:
                dialog.accept()
                self.finances_action.setChecked(True)

        def analyze(excerpt):
            if self.workspace_state['selection'] == selection:
                self.conversation_panel.analyze_content_results(account, excerpt)

        dialog.research_requested.connect(research)
        dialog.finances_requested.connect(finances)
        dialog.analysis_requested.connect(analyze)
        try:
            dialog.exec()
        finally:
            dialog.research_requested.disconnect(research)
            dialog.finances_requested.disconnect(finances)
            dialog.analysis_requested.disconnect(analyze)
            dialog.deleteLater()

    def _open_contracts(self):
        from .contracts_dialog import ContractsDialog

        selection = self.workspace_state['selection']
        account = account_selection_id(selection)
        niche = self._account_niche_in(account, CONTRACT_NICHES)
        if not niche:
            return
        dialog = ContractsDialog(self, self.host.contracts, account, self.host.research)

        def draft(excerpt):
            if self.workspace_state['selection'] != selection:
                dialog.status.setText('Account selection changed; reopen this account to prepare the proposal.')
                return
            self.conversation_panel.draft_contract_proposal(account, excerpt)

        def research():
            self._research_account_report(selection, niche, dialog,
                'Find live contracts and direct business opportunities with direct public evidence. '
                'Compare fixed-price, recurring, and funded work, existing customer needs, and demonstrable business problems. '
                'Assess real compensation, scope, effort, required skills, fees, customer legitimacy, and likelihood. '
                'Open the original posting where possible and record the checked date, application deadline, '
                'location eligibility, payment terms, and whether the posting remains open; mark unknowns explicitly. '
                'Identify deposit scams and other risks. Suggest bounded proposals for review and include direct links. '
                'Assess applicable contact rules and consent without treating public contact details as permission. '
                'For each finding provide a distinct title, customer, opportunity type, original URL, '
                'and clearly separated evidence for compensation, scope, effort, skills, fees, legitimacy, '
                'likelihood, and risks so it can be recorded in the account opportunity tracker. '
                'Also provide a JSON array in a fenced block: each item has kind (fixed, recurring, funded, existing, or direct), '
                'title, customer, source (original HTTPS URL), and evidence object with keys compensation, scope, effort, '
                'skills, fees, customer, likelihood, and risk. Use explicit unknowns; never invent facts. '
                'Avoid speculative implementation, mass messaging, and all outreach or submission actions.',
                report_kind='contract_opportunities')

        def open_delivery(ident):
            if self.workspace_state['selection'] == selection:
                dialog.accept()
                self._open_private_project(ident)

        dialog.proposal_requested.connect(draft)
        dialog.research_requested.connect(research)
        dialog.delivery_selected.connect(open_delivery)
        try:
            dialog.exec()
        finally:
            dialog.proposal_requested.disconnect(draft)
            dialog.research_requested.disconnect(research)
            dialog.delivery_selected.disconnect(open_delivery)
            dialog.deleteLater()

    def _open_job_applications(self):
        from .applications_dialog import ApplicationsDialog

        selection = self.workspace_state['selection']
        account = account_selection_id(selection)
        niche = self._job_search_niche(account)
        if not niche:
            return
        dialog = ApplicationsDialog(self, self.host.applications, account, self.host.research)

        def draft(excerpt):
            self.conversation_panel.draft_job_application(account, excerpt)

        def research():
            self._research_job_openings(selection, niche, dialog)

        def open_employment(ident):
            dialog.accept()
            self._sync_account_tree()
            self.select(ident.replace('-', ':', 1))

        dialog.draft_requested.connect(draft)
        dialog.research_requested.connect(research)
        dialog.employment_selected.connect(open_employment)
        try:
            dialog.exec()
        finally:
            dialog.draft_requested.disconnect(draft)
            dialog.research_requested.disconnect(research)
            dialog.employment_selected.disconnect(open_employment)
            dialog.deleteLater()

    def _research_job_openings(self, selection, niche, dialog):
        self._research_account_report(selection, niche, dialog,
            'Find current remote employment openings from direct employer or authorized application pages. '
            'For each opening verify the employer, current availability and direct application URL. '
            'Check compensation, qualifications, geographic and Canadian eligibility, work hours, flexibility, '
            'responsibilities, AI use, confidentiality, personal involvement, fees, and scams or other risks. '
            'Prefer manageable, asynchronous or deliverable-oriented work. Cite direct evidence and mark unknowns. '
            'Include one fenced JSON array for import into Job applications. Each item must contain employer, title, '
            'direct_url (a direct HTTPS application URL), and evidence (an object with any known keys from '
            'legitimacy, availability, compensation, qualifications, geography, canada, hours, flexibility, '
            'responsibilities, ai_policy, confidentiality, involvement, cost_risk). Use concise text values '
            'with direct sources and dates checked; omit unknown fields. Include [] when no openings qualify. '
            'These are unverified leads for owner review and must not imply an application was submitted. '
            'Skip unverifiable listings and take no application or contact actions.', report_kind='job_openings')

    def _research_account_report(self, selection, niche, dialog, instructions, *, report_kind=None):
        focus, accepted = self._ask_idea(optional=True)
        if not accepted:
            return
        if self.workspace_state['selection'] != selection:
            dialog.status.setText('Account selection changed; reopen the original account to start research.')
            return
        instructions += ' Owner focus: ' + focus
        try:
            options = {'report_kind': report_kind} if report_kind else {}
            self.host.research.start_account(selection, niche, instructions=instructions, budget='0',
                                             review_only=True, **options)
        except (OSError, ValueError, sqlite3.Error) as error:
            dialog.status.setText(str(error)[:400])
        else:
            dialog.accept()
            self._refresh_integrated_research()

    def _new_income_account(self):
        from .project_management import _niche
        selection = self.workspace_state['selection']
        title = self.creation_name.text().strip()
        if not title:
            title, accepted = QInputDialog.getText(self, 'Create Franchise', 'Franchise name:')
            if not accepted or self.workspace_state['selection'] != selection:
                return
        try:
            parent_id = account_selection_id(selection)
            private_id = private_project_id(selection)
            current = self._current_project(selection) if not parent_id else None
            if parent_id:
                parent = self.host.income_accounts.get(parent_id)
                if not parent:
                    raise ValueError('The parent franchise is unavailable.')
                niche_id = parent['niche_id']
            elif private_id:
                project = self.host.private_projects.get(private_id)
                if project['state'] == 'complete':
                    raise ValueError('Reopen the completed project before adding a subfranchise.')
                parent_id = private_id
                niche_id = self.host.income_accounts.get(project['account_id'])['niche_id']
            elif current:
                if current[3] == 'complete':
                    raise ValueError('Reopen the finished project before adding a subfranchise.')
                parent_id = current[2]['id']
                niche_id = current[2]['niche_id']
            else:
                _, niche = _niche(self.repo, selection)
                if not niche.get('parent'):
                    raise ValueError('Choose a subniche to create a franchise.')
                niche_id = niche['id']
            ident = self.host.income_accounts.create(niche_id, title, self.creation_idea.toPlainText(),
                                                    parent_id=parent_id)
            self._sync_account_tree()
            if parent_id:
                self.select(ident.replace('-', ':', 1))
            else:
                self._refresh_income_accounts(selection)
                self.account_choice.setCurrentIndex(self.account_choice.findData(ident))
            return ident
        except (OSError, ValueError, sqlite3.Error) as error:
            self.notice.setText('Could not create franchise: ' + str(error)[:400])
            self.notice.show()

    def _new_private_subproject(self):
        ident = private_project_id(self.workspace_state['selection'])
        if not ident:
            return
        try:
            child = self.host.private_projects.create_child(
                ident, self.creation_name.text().strip() or 'Empty project',
                notes=self.creation_idea.toPlainText())
            self._open_private_project(child)
        except (OSError, ValueError, OverflowError, sqlite3.Error) as error:
            self.notice.setText(str(error)[:400])
            self.notice.show()

    def _new_project(self, *, nested=False, for_account=False):
        """Schedule the expensive index rebuild without freezing the GUI."""
        if self._project_creation is not None:
            return  # Ignore repeated clicks while the first creation is running.
        selection = self.workspace_state.get('selection') or ''
        current = self._current_project(selection) if nested else None
        if nested and not current:
            return
        niche = tree_parent(selection) if nested else selection
        selected_account = account_selection_id(selection)
        if for_account and selected_account:
            account = self.host.income_accounts.get(selected_account)
            niche = next((row[0] for row in self._niche_entries if account and row[4] == account['niche_id']), '')
        if not self._selected_niche(niche) or not self._is_subniche(niche):
            return
        account_id = self.account_choice.currentData() if for_account else None
        if for_account and account_id is None:
            return
        self.new_project.setEnabled(False)
        try:
            from .project_management import create_project
            options = {'parent_project': current[2]['id']} if current else {}
            if self.creation_name.text().strip():
                options['title'] = self.creation_name.text().strip()
            if self.creation_idea.toPlainText().strip():
                options['instructions'] = self.creation_idea.toPlainText()
            if account_id is not None:
                options['account_id'] = account_id
            if nested or for_account:
                options['accounts'] = self.host.income_accounts
            if options or self._load_project_days() != '21':
                options['window_days'] = int(self._load_project_days())
            future = self._creation_pool.submit(create_project, self.repo, niche, **options)
            self._project_creation = (selection, future)
            self.notice.setText('Creating project… Other controls remain usable.')
        except (OSError, ValueError, RuntimeError) as error:
            self.new_project.setEnabled(True)
            self.notice.setText('Could not start project creation: ' + str(error)[:400])
        self.notice.show()

    def _new_niche(self):
        selection = self.workspace_state.get('selection') or ''
        if not self._selected_niche(selection):
            return
        title, accepted = QInputDialog.getText(self, 'New niche folder', 'Name for the subniche:')
        if not accepted:
            return
        try:
            from .project_management import create_niche
            outcome = create_niche(self.repo, selection, title)
            self._refresh_after_edit(outcome['path'])
            self.notice.setText('Created subniche: ' + outcome['title'] + '.')
        except (OSError, ValueError, RuntimeError) as error:
            self.notice.setText('Could not create niche: ' + str(error)[:400])
        self.notice.show()

    def _delete_niche(self):
        selection = self.workspace_state.get('selection') or ''
        title = self._selected_niche(selection)
        if not title:
            return
        descendants = [row for row in self._niche_entries if row[0].startswith(selection + '/')]
        projects = sum(not directory and name.startswith(selection + '/')
                       for name, directory in self._project_entries)
        answer = QMessageBox.question(
            self, 'Delete niche',
            f'Delete “{title}”, including {len(descendants)} subniche(s) and {projects} project(s)? '
            'The entire folder and its work will be moved to a recoverable local backup. '
            'Completed project receipts are kept.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            from .project_management import delete_niche
            outcome = delete_niche(self.repo, selection, accounts=self.host.income_accounts)
            self._refresh_after_edit(PurePosixPath(selection).parent.as_posix())
            self.notice.setText('Niche deleted. Recoverable backup: ' + outcome['trash_path'])
        except (OSError, ValueError, RuntimeError) as error:
            self.notice.setText('Could not delete niche: ' + str(error)[:400])
        self.notice.show()

    def _delete_project(self):
        if self._project_deletion is not None:
            return
        current = self._current_project()
        if current is None or self._tree_mode != 'projects':
            return
        path, _, meta, _ = current
        selection = path.relative_to(self.repo).as_posix()
        try:
            expected_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as error:
            self.notice.setText('Could not read project: ' + str(error)[:400])
            self.notice.show()
            return
        answer = QMessageBox.question(
            self, 'Delete project',
            'Delete “' + meta['title'] + '” (' + meta['id'] + ')?\n\n'
            'The entire project directory, including project.md and work/, '
            'will be moved into a recoverable local backup. '
            'Other projects and completed-project receipts remain intact.\n\n'
            'This does not stop any independently running external Codex process.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            from .project_management import delete_project
            self.delete_project.setEnabled(False)
            future = self._creation_pool.submit(delete_project, self.repo, selection,
                                                expected_sha256=expected_sha256, accounts=self.host.income_accounts)
            self._project_deletion = (selection, path.parent.parent.relative_to(self.repo).as_posix(), future)
            self.notice.setText('Deleting project and preparing its recovery backup…')
        except (OSError, ValueError, RuntimeError) as error:
            self.delete_project.setEnabled(True)
            self.notice.setText('Could not delete project: ' + str(error)[:400])
        self.notice.show()

    def _paste_project(self):
        current = self._current_project()
        if not current or current[3] != 'working_phase_1':
            return
        from .project_update import replace_project_text, snapshot_sha256
        path, raw, meta, phase = current
        selection = path.relative_to(self.repo).as_posix()
        dialog = QDialog(self)
        dialog.setWindowTitle('Paste project text · ' + meta['title'])
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        label = QLabel('Paste the complete project text, including its JSON metadata. '
                       'A verified Phase 1b record advances automatically to Phase 2. Drafts stay in Phase 1. '
                       'The previous version is backed up; work/ is preserved.')
        label.setWordWrap(True)
        layout.addWidget(label)
        editor = QPlainTextEdit()
        editor.setAccessibleName('Project text to paste')
        editor.setPlaceholderText('Paste the complete project record here…')
        clipboard = QApplication.clipboard().text()
        if clipboard.lstrip().startswith(('---', '```', '~~~~')):
            editor.setPlainText(clipboard)
        layout.addWidget(editor, 1)
        error_label = QLabel()
        error_label.setWordWrap(True)
        error_label.setStyleSheet(f'color: {DANGER};')
        layout.addWidget(error_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Save project text')
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        saved = []
        def save():
            try:
                saved.append(replace_project_text(self.repo, selection, editor.toPlainText(),
                             expected_sha256=snapshot_sha256(raw)))
            except (OSError, ValueError, RuntimeError) as error:
                error_label.setText(str(error)[:600])
                return
            dialog.accept()
        buttons.accepted.connect(save)
        try:
            result = dialog.exec()
        finally:
            # Disconnect closures before Qt destroys the parent window. Keeping
            # a closed dialog's Python/Qt reference cycle can defer destruction
            # into an unrelated garbage collection while another window opens.
            buttons.accepted.disconnect(save)
            buttons.rejected.disconnect(dialog.reject)
            dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted and saved:
            self._refresh_after_edit(selection)
            self.notice.setText('Verified research saved. Phase 2 is ready.'
                                if saved[-1]['advanced'] else
                                'Research draft saved in Phase 1. Run Phase 1b verification before advancing.')
            self.notice.show()

    def _set_workspace_label(self, title=None):
        label = title.strip() if isinstance(title, str) and title.strip() else 'Chat ' + self.workspace_id
        self.chat_label.setText(label)
        self.chat_label.setToolTip(label)
        self.setWindowTitle('Portfolio Manager | ' + label)
        if hasattr(self, 'record_heading'):
            selection = self.workspace_state.get('selection', '.') if self.workspace_state else '.'
            niche = self._selected_niche(selection)
            heading = title.strip() if isinstance(title, str) and title.strip() else (
                niche if niche else 'Portfolio' if selection in {'.', 'business_portfolio', 'business_portfolio/niches'} else PurePosixPath(selection).name)
            self.record_heading.setText(heading)

    def _refresh_preview_if_changed(self, selection):
        if account_selection_id(selection) or private_project_id(selection) or account_completion_selection(selection):
            return
        try:
            path = context_path(self.repo, selection)
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, path.is_dir())
            if path.is_dir() and self._preview_readme:
                readme = context_path(self.repo, self._preview_readme)
                info = readme.stat()
                signature += (info.st_mtime_ns, info.st_ctime_ns, info.st_size)
        except (ValueError, OSError):
            signature = None
        if signature != self._preview_signature:
            self._preview(selection)

    def _show_completion(self, record, ident):
        self._set_workspace_label(record.get('title'))
        title = html.escape(str(record.get('title', ident)))
        description = html.escape(str(record.get('description', 'No description provided.')))
        rows = [f'<h2>{title}</h2><p>{description}</p>']
        metadata = [
            ('Finished', str(record.get('completed_at', ''))[:10]),
            ('Original deadline', record.get('due_date')),
            ('Deadline timezone', record.get('deadline_timezone')),
            ('Priority', record.get('priority')),
            ('Platforms', ', '.join(dict.fromkeys(_project_platforms(record)))),
            ('Retained artifacts', record.get('artifact_directory')),
            ('Recoverable project', record.get('recovery_project')),
        ]
        rows.append('<p>' + '<br>'.join('<strong>' + html.escape(label) + ':</strong> ' +
                    html.escape(str(value)) for label, value in metadata if value) + '</p>')
        for heading, field in (('Where to buy or download', 'sale_links'),
                               ('Where it is marketed', 'marketing_links'),
                               ('Other useful links', 'other_links')):
            links = record.get(field, [])
            if not isinstance(links, list):
                continue
            safe = [str(link) for link in links if isinstance(link, str)
                    and link.startswith(('https://', 'http://'))]
            if not safe and record.get('income_model', PRODUCT) != PRODUCT:
                continue  # No invented sale or marketing link for private income.
            rows.append(f'<h3>{heading}</h3>')
            if safe:
                rows.extend(f'<p><a href="{html.escape(link, quote=True)}">{html.escape(link)}</a></p>'
                            for link in safe)
            else:
                rows.append('<p>Not recorded.</p>')
        if record.get('outcome_evidence'):
            proof = record['outcome_evidence']
            rows.append('<h3>Initial scope verification</h3><p>' + html.escape(str(record.get('completion_scope', ''))) + '</p>')
            rows.append('<p>Sanitized evidence reference: ' + html.escape(str(proof.get('path', ''))) + '</p>')
        for child in record.get('completed_children', ()):
            rows.append('<p><strong>' + html.escape(str(child.get('title', child.get('id', ''))))
                        + '</strong> · ' + html.escape(str(child.get('description', ''))) + '</p>')
        snapshot = record.get('completed_record')
        if isinstance(snapshot, str) and snapshot:
            rows.append('<p>Full research and phase evidence retained in the completion files.</p>')
        history = record.get('completion_history', [])
        if isinstance(history, list) and history:
            rows.append(f'<p>Earlier completions retained: {len(history)}</p>')
        rows.append('<p><small>Saved completion record · remains after the work folder is deleted</small></p>')
        self.completed_detail.setHtml(''.join(rows))
        self.completed_detail.show()
        self.preview.hide()

    def _preview(self, selection):
        self._set_workspace_label()
        self._refresh_prompt_menu(selection)
        self._phase_project = None
        self.phase_controls.hide()
        self.image.clear()
        self.image_scroll.hide()
        self.project_tabs.hide()
        self.completed_detail.hide()
        self.preview.show()
        self._preview_readme = None
        self._preview_future = None
        if private_project_id(selection):
            self.preview.hide()
            self._preview_signature = None
            project = self.private_project_panel.record
            self._set_workspace_label(project['title'] if project else 'Private franchise project')
            return
        account_id = account_selection_id(selection)
        if account_id:
            account = self.host.income_accounts.get(account_id)
            self._set_workspace_label(account['title'] if account else None)
            self.preview.hide()
            self._preview_signature = None
            return
        completion = account_completion_selection(selection)
        if completion:
            self._preview_signature = None
            record = self.host.income_accounts.completion_record(*completion)
            if record:
                self._show_completion(record, completion[1])
            else:
                self.preview.setPlainText('The retained completion is unavailable.')
            return
        try:
            path = context_path(self.repo, selection)
            stat = path.stat()
            self._preview_signature = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, path.is_dir())
            if path.is_dir():
                self.preview.setPlainText(f'{selection}\n\nLoading folder…')
                self._preview_future = (selection, self._pool.submit(folder_preview, self.repo, selection))
                return
            if (path.parent == self.repo / 'business_portfolio/completed_projects'
                    and path.suffix.lower() == '.json'):
                record = json.loads(path.read_text(encoding='utf-8'))
                if record.get('project_phase') != 'complete' or record.get('id') != path.stem:
                    raise ValueError('Invalid completion receipt.')
                self._show_completion(record, path.stem)
                return
            suffix = path.suffix.lower()
            size = path.stat().st_size
            if suffix in IMAGE_FORMATS and size <= 12_000_000:
                reader = QImageReader(str(path), IMAGE_FORMATS[suffix])
                reader.setAutoDetectImageFormat(False)
                dimensions = reader.size()
                if dimensions.isValid() and dimensions.width() * dimensions.height() <= 12_000_000:
                    image = reader.read()
                    if not image.isNull():
                        self.image.setPixmap(QPixmap.fromImage(image))
                        self.image.adjustSize()
                        self.preview.hide()
                        self.image_scroll.show()
                        return
            if suffix in TEXT_SUFFIXES or path.name in {'README', 'LICENSE', 'Makefile'}:
                is_project = (suffix == '.md' and project_record_leaf(selection) and
                              (path.is_relative_to(self.repo/'business_portfolio/niches') or
                               path.is_relative_to(self.repo/'business_portfolio/archive/2026-11-15-legacy/niches') or
                               path.is_relative_to(self.repo/'business_portfolio/archive/2026-11-15-taxonomy-view-v1/niches')))
                limit = 5_000_000 if is_project else MAX_PREVIEW
                with path.open('rb') as file:
                    data = file.read(limit + 1)
                if b'\x00' not in data:
                    self.preview.setPlainText(data[:MAX_PREVIEW].decode('utf-8', errors='replace') +
                                              ('\n\nPreview shortened.' if len(data) > MAX_PREVIEW else ''))
                    if is_project and len(data) <= limit:
                        self._project_detail(data.decode('utf-8', errors='replace'), selection,
                                             archived='/archive/' in '/'+selection)
                    return
            self.preview.setPlainText(f'{path.name}\n{size:,} bytes\nPreview unavailable for this file.')
        except (ValueError, OSError):
            self._preview_signature = None
            self.preview.setPlainText('The selected path is unavailable.')

    def _project_detail(self, raw, selection, *, archived):
        from business_portfolio.tools.build_browser import parse_project
        from .project_lifecycle import project_phase
        try:
            meta, body = parse_project(raw, selection)
        except ValueError:
            return
        self._set_workspace_label(meta.get('title'))
        purpose = re.search(r'^\*\*Purpose:\*\*\s*(.+)$', body, re.M)
        overview = [meta['title'], '', 'Preserved history' if archived else 'Current project',
                    'Niche: ' + meta['niche_path'].replace('-', ' '),
                    'Phase: ' + (meta.get('project_phase', 'Historical') if archived else display_phase(meta, project_phase(meta))),
                    'Work status: ' + meta['work_state'].replace('_', ' '),
                    'Evidence: ' + meta['commercial_validation'].replace('_', ' '),
                    'Supported platforms: ' + (', '.join(meta.get('platforms_supported', [])) or 'None verified'),
                    'Proposed platforms: ' + (', '.join(meta.get('platforms_proposed', [])) or 'Not specified'),
                    '', purpose.group(1) if purpose else 'See the complete record for scope and evidence.',
                    '', 'Next step:', meta['next_action']]
        if archived:
            overview += ['', 'Review the latest private checkpoint and external state before restoring.']
        else:
            from .project_lifecycle import read_completions
            receipts = read_completions(self.repo)
            receipts.extend(self.host.income_accounts.project_child_outcomes(meta['id']))
            children = [child for child in receipts if child.get('parent_project') == meta['id']]
            if children:
                overview += ['', 'Completed subprojects']
                for child in children:
                    overview.append(f"{child.get('title', child.get('id', ''))}: {child.get('description', '')}")
                    for field in ('sale_links', 'marketing_links', 'other_links'):
                        overview.extend(child.get(field, ()))
        self.project_overview.setPlainText('\n'.join(overview))
        from .record_folders import project_panels
        static_html, progress_html = project_panels(meta, body, archived)
        self.project_summary.setHtml(static_html)
        self.project_progress.setHtml(progress_html)
        work_folder = str(PurePosixPath(selection).parent / 'work') if PurePosixPath(selection).name == 'project.md' else 'Legacy file; migrate to project-folder layout for new work.'
        self.project_files.setPlainText('Project record:\n' + selection +
            '\n\nOwned work folder:\n' + work_folder +
            '\n\nKeep code, assets, drafts and tests under work/.')
        results = meta.get('public_results', [])
        self.project_results.setPlainText('\n'.join(r['label'] + ' — ' + r['path'] for r in results)
            if results else 'No verified public results are declared for this project.')
        done = re.findall(r'^\s*- \[[xX]\] (.+)$', body, re.M)
        remaining = re.findall(r'^\s*- \[ \] (.+)$', body, re.M)
        stage = meta.get('project_phase', 'working_phase_2') if archived else project_phase(meta)
        from business_portfolio.tools.project_workflow import progress_estimate
        label = stage[-1] if not archived and stage in {'working_phase_2', 'working_phase_3', 'working_phase_4'} else ''
        value = progress_estimate(meta, body) if label else None
        estimate = ('Phase ' + label + ' completion estimate: ' + value + '% (best guess)'
                    if label and value is not None else 'Progress percentage: not measured.')
        self.project_tasks.setPlainText('Completed\n' + ('\n'.join('• ' + item for item in done) if done else
            'No completed tasks recorded.') + '\n\nRemaining\n' +
            ('\n'.join('• ' + item for item in remaining) if remaining else
             'No remaining checklist recorded; see the next step.') +
            '\n\n' + estimate)
        self.project_record.setPlainText(raw)
        if not archived and project_record_leaf(selection) and self._tree_mode == 'projects':
            stage = project_phase(meta)
            self._phase_project = selection
            self._displayed_phase = stage
            phase_number = int(stage[-1]) if stage != 'complete' else 5
            for index in range(self.phase_selector.count()):
                value = self.phase_selector.itemData(index)
                self.phase_selector.setItemText(index, display_phase(meta, value))
                number = int(value[-1]) if value != 'complete' else 5
                self.phase_selector.model().item(index).setEnabled(
                    number <= 4 and (number <= phase_number or
                                     (phase_number in (2, 3) and number == phase_number + 1)))
            self.phase_selector.setCurrentIndex(self.phase_selector.findData(stage))
            self.phase_selector.setEnabled(True)
            self._phase_choice_changed()
            self.phase_controls.show()
        self.project_tabs.setCurrentIndex(0)
        self.project_tabs.show()
        self.preview.hide()

    def _phase_choice_changed(self):
        current = getattr(self, '_displayed_phase', None)
        target = self.phase_selector.currentData()
        if target and target != current:
            if current in {'working_phase_2', 'working_phase_3'} and target == (
                    'working_phase_' + str(int(current[-1]) + 1)):
                self.phase_apply.setText('Manually advance to Phase ' + str(int(current[-1]) + 1))
                self.phase_apply.setEnabled(True)
            else:
                self.phase_apply.setText('Update phase')
                self.phase_apply.setEnabled(target in {'working_phase_1', 'working_phase_2',
                                                       'working_phase_3', 'working_phase_4'} and
                                            (current == 'complete' or
                                             (current is not None and int(target[-1]) < int(current[-1]))))
        elif current == 'working_phase_1':
            self.phase_apply.setText('Paste verified research to advance')
            self.phase_apply.setEnabled(False)
        elif current in {'working_phase_2', 'working_phase_3'}:
            self.phase_apply.setText('Manually advance to Phase ' + str(int(current[-1]) + 1))
            self.phase_apply.setEnabled(True)
        else:
            self.phase_apply.setText('Codex verifies completion')
            self.phase_apply.setEnabled(False)

    def _apply_project_phase(self):
        """Research advances by verified paste; retain execution recovery controls."""
        selection = self._phase_project
        if not selection:
            return
        from .project_lifecycle import set_phase, project_phase, record_path
        from business_portfolio.tools.build_browser import parse_project
        target = self.phase_selector.currentData()
        try:
            path = record_path(self.repo, selection)
            metadata, _ = parse_project(path.read_text(encoding='utf-8'), selection)
            current = project_phase(metadata)
            if current == 'working_phase_1':
                raise ValueError('Paste the verified Phase 1b research record to advance.')
            if target == current:
                if current not in {'working_phase_2', 'working_phase_3'}:
                    raise ValueError('Only Codex can verify completion after Phase 4.')
                target = 'working_phase_' + str(int(current[-1]) + 1)
            if target not in {'working_phase_1', 'working_phase_2', 'working_phase_3', 'working_phase_4'}:
                raise ValueError('Only Codex can verify completion after Phase 4.')
            backwards = current == 'complete' or int(target[-1]) < int(current[-1])
            override = not backwards and current in {'working_phase_2', 'working_phase_3'}
            if override and QMessageBox.question(
                    self, 'Manually advance unverified phase',
                    f'Advance from {display_phase(metadata, current)} to {display_phase(metadata, target)} '
                    'without verified completion of the current phase?\n\n'
                    'This is a recovery override, NOT proof that build, release or marketing '
                    'was finished. Any unfinished tasks and blockers must be checked '
                    'before the next phase performs release or promotion.',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                self._preview(selection)
                return
            if backwards and QMessageBox.question(
                    self, 'Change project phase',
                    f'Move this project from {display_phase(metadata, current)} back to {display_phase(metadata, target)}?'
                    + (' This archives the current Finished Projects receipt until completion is verified again.' if current == 'complete' else '')
                    + ' The canonical record will be updated.') != QMessageBox.StandardButton.Yes:
                self._preview(selection)
                return
            set_phase(self.repo, selection, target, actor='user')
            self.notice.setText(('Manual override recorded as NOT VERIFIED. ' if override else '') +
                                display_phase(metadata, target) + ' is ready. Copy its prompt to continue.')
            self.notice.show()
            self._preview(selection)
            self._refresh_project_phase_rows()
        except (OSError, ValueError, TypeError) as error:
            self.notice.setText('Could not update project phase: ' + str(error)[:300])
            self.notice.show()
            self._preview(selection)

    def closeEvent(self, event):
        if self._project_deletion is not None:
            self._finish_project_deletion()
            if self._project_deletion is not None:
                self.notice.setText('Project deletion is still in progress. Please wait until it finishes.')
                self.notice.show()
                event.ignore()
                return
        self._closing = True
        self._navigation_settings.setValue('expanded/' + self.workspace_id, sorted(self._expanded_records))
        self._navigation_settings.sync()
        self._sync.stop()
        if self.worker_manager_panel is not None:
            self.worker_manager_panel.shutdown()
        # Qt owns these children. Remove Python event filters and callbacks
        # before native deferred deletion, rather than leaving reference cycles
        # to be collected while another workspace is being constructed.
        for widget in self._drop_targets:
            widget.removeEventFilter(self)
        self._drop_targets = ()
        self.prompt_menu.clear()
        self.creation_panel.settings = None
        self.creation_panel.share_context = None
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._milestone_pool.shutdown(wait=False, cancel_futures=True)
        self._creation_pool.shutdown(wait=False, cancel_futures=True)
        self.on_close(self.workspace_id)
        event.accept()
