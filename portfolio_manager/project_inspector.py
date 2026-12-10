"""Native, read-only project inspector with a compact dashboard and task browser.

The canonical record remains the source of truth. Phase history, estimated
progress and completed checklist items are separate facts, not proof of one
another. The inspector never changes a record or advances a workflow.
"""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timezone
import html
import re
from urllib.parse import urlsplit

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFrame,
                               QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QPlainTextEdit, QProgressBar, QPushButton,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from business_portfolio.tools.income_models import display_phase, income_model, PRODUCT
from business_portfolio.tools.project_workflow import phase_of, progress_estimate
from .theme import GOLD


STYLE = """
QFrame[inspectorRole="card"] {
    background: #101e33; border: 1px solid #2d4462; border-radius: 10px;
}
QFrame[inspectorRole="next"] {
    background: #182a40; border: 1px solid #5b523c; border-left: 3px solid #e6c27a;
    border-radius: 8px;
}
QFrame[inspectorRole="metric"] {
    background: #1a2d46; border: 1px solid #304761; border-radius: 7px;
}
QFrame[inspectorRole="stage"] {
    background: #14243b; border: 1px solid #2d4462; border-radius: 6px;
}
QFrame[inspectorRole="stage"][stageState="current"] {
    background: #35352f; border: 1px solid #e6c27a;
}
QFrame[inspectorRole="stage"][stageState="earlier"] {
    background: #1a2d46; border: 1px solid #49617b;
}
QFrame[inspectorRole="stage"][stageState="complete"] {
    background: #17372f; border: 1px solid #4f8872;
}
QFrame[inspectorRole="separator"] { background: #2d4462; border: 0; }
QLabel[inspectorText="heading"] { color: #e6c27a; font-weight: 650; font-size: 15px; }
QLabel[inspectorText="caption"] { color: #b8c6da; font-size: 11px; }
QLabel[inspectorText="value"] { color: #f4f1e9; font-weight: 600; font-size: 14px; }
QLabel[inspectorText="percentage"] { color: #e6c27a; font-size: 35px; font-weight: 700; }
QLabel[inspectorText="stageNumber"] { color: #e6c27a; font-weight: 650; font-size: 13px; }
QLabel[inspectorText="group"] { color: #e6c27a; font-weight: 600; font-size: 12px; }
QLabel[inspectorText="task"] { color: #f4f1e9; font-size: 13px; }
QLabel[inspectorText="done"] { color: #a7d9bf; font-weight: 700; }
QLabel[inspectorText="pending"] { color: #e6c27a; font-weight: 700; }
QLabel[inspectorTone="warning"] { color: #ffb4a9; }
QLabel[inspectorTone="positive"] { color: #a7d9bf; }
QLabel[inspectorTone="gold"] { color: #e6c27a; }
QProgressBar#inspectorProgress {
    background: #243b57; border: 0; border-radius: 5px; min-height: 10px; max-height: 10px;
}
QProgressBar#inspectorProgress::chunk { background: #e6c27a; border-radius: 5px; }
QToolButton[inspectorFilter="true"] {
    background: #14243b; color: #b8c6da; border: 1px solid #3b536e;
    border-radius: 5px; padding: 6px 9px; min-height: 16px;
}
QToolButton[inspectorFilter="true"]:checked {
    background: #304a70; color: #f4f1e9; border-color: #e6c27a; font-weight: 600;
}
QToolButton[inspectorFilter="true"]:hover, QToolButton[inspectorFilter="true"]:focus {
    border-color: #e6c27a;
}
QLineEdit#inspectorTaskSearch { background: #14243b; border-color: #3b536e; }
"""


@dataclass(frozen=True)
class ChecklistTask:
    group: str
    text: str
    done: bool


_CHECKBOX = re.compile(r'^([ \t]*)(?:[-+*]|\d+[.)])\s+\[([ xX])\]\s+(.+?)\s*$')
_HEADING = re.compile(r'^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$')
_FENCE = re.compile(r'^ {0,3}(\x60{3,}|~{3,})(.*)$')
_LIST = re.compile(r'^\s*(?:[-+*]|\d+[.)])\s+')


def checklist_tasks(body):
    """Keep task order, heading context and wrapped descriptions; ignore code."""
    tasks, headings = [], []
    current = None
    fence = None

    def finish():
        nonlocal current
        if current is not None:
            group, done, indent, parts = current
            tasks.append(ChecklistTask(group, '\n'.join(parts), done))
            current = None

    for line in body.splitlines():
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            finish()
            fence = marker[1]
            continue
        heading = _HEADING.match(line)
        if heading:
            finish()
            level = len(heading[1])
            headings = [(n, title) for n, title in headings if n < level]
            headings.append((level, heading[2].strip()))
            continue
        check = _CHECKBOX.match(line)
        if check:
            finish()
            group = ' / '.join(title for _, title in headings[-2:]) or 'General tasks'
            current = (group, check[2].casefold() == 'x', len(check[1].expandtabs(4)), [check[3]])
            continue
        if current is not None:
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
            if line.strip() and indent > current[2] and not _LIST.match(line):
                current[3].append(line.strip())
            else:
                finish()
    finish()
    return tuple(tasks)


def _word(value, fallback='Not recorded'):
    return str(value).replace('_', ' ').strip().capitalize() if value else fallback


def _date_hint(value, phase, today=None):
    if not value:
        return 'No deadline recorded', ''
    try:
        due = date.fromisoformat(value)
    except (TypeError, ValueError):
        return 'Recorded deadline', ''
    if phase == 'complete':
        return 'Original deadline', ''
    days = (due - (today or datetime.now(timezone.utc).date())).days
    if days < 0:
        return f'{abs(days)} day{"s" if days != -1 else ""} overdue (UTC)', 'warning'
    if days == 0:
        return 'Due today (UTC)', 'gold'
    return f'{days} day{"s" if days != 1 else ""} remaining (UTC)', ''


def _values(meta, key):
    value = meta.get(key)
    if not isinstance(value, (tuple, list)):
        return (str(value),) if value else ()
    return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _brief(meta, body):
    value = meta.get('description')
    if not isinstance(value, str) or not value.strip():
        brief = re.search(r'(?ms)^## (?:Project brief|Project overview|Description|Project description)\s*\n(.*?)(?=^## |\Z)', body)
        purpose = re.search(r'(?m)^\*\*Purpose:\*\*\s*(.+)$', body)
        value = brief.group(1).strip() if brief else purpose.group(1).strip() if purpose else ''
    value = value.strip()
    if len(value) > 1600:
        return value[:1597].rsplit(' ', 1)[0].rstrip() + '…', True
    return value or 'No description recorded. The full project record is available below.', False


def _safe_url(value):
    if not isinstance(value, str) or len(value) > 8192 or any(ord(c) < 32 or c.isspace() for c in value):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme in {'http', 'https'} and bool(parsed.hostname) and not (parsed.username or parsed.password)
    except ValueError:
        return False


def recorded_links(meta):
    """Keep the original categories and labels. Never link arbitrary protocols."""
    groups = OrderedDict()
    for key, title in (('sale_links', 'Product / access'), ('release_urls', 'Release'),
                       ('marketing_links', 'Marketing'), ('other_links', 'Other resources'),
                       ('public_results', 'Recorded results')):
        entries = meta.get(key, ())
        if not isinstance(entries, (list, tuple)):
            continue
        seen, rows = set(), []
        for entry in entries:
            if isinstance(entry, dict):
                value, label = entry.get('path'), entry.get('label')
            else:
                value, label = entry, None
            if not isinstance(value, str) or not value.strip() or value in seen:
                continue
            external = _safe_url(value)
            if not external and (key != 'public_results' or not isinstance(entry, dict)):
                continue
            seen.add(value)
            rows.append((str(label or (urlsplit(value).hostname if external else 'Saved artifact')), value, external))
        if rows:
            groups[title] = tuple(rows)
    return groups


def inspector_data(meta, body, raw, percent, measured, children=(), *, archived=False):
    phase = phase_of(meta)
    number = 5 if phase == 'complete' else int(phase[-1])
    model = income_model(meta)
    brief, shortened = _brief(meta, body)
    return dict(
        id=meta['id'], title=meta['title'], phase=phase, number=number,
        phase_title=display_phase(meta, phase).split(' · ', 1)[-1],
        phase_names=('Research', 'Build & test', 'Release', 'Marketing') if model == PRODUCT else
                    ('Research', 'Prepare', 'Execute', 'Optimize'),
        phase_full=tuple(display_phase(meta, 'working_phase_' + str(i)) for i in range(1, 5)),
        percent=int(percent), measured=bool(measured), phase_estimate=progress_estimate(meta, body),
        work_state=_word(meta.get('work_state')), work_state_raw=meta.get('work_state'),
        evidence=_word(meta.get('commercial_validation')), evidence_raw=meta.get('commercial_validation'),
        priority=meta.get('priority') or 'Not set', due=meta.get('due_date'),
        next_action=meta.get('next_action') or 'No next action recorded.',
        effort=meta.get('estimated_effort_hours'), description=brief, shortened=shortened,
        niche=str(meta.get('niche_path', '')).replace('-', ' ').replace('/', ' / '),
        created=meta.get('created_date'), updated=meta.get('last_reviewed'),
        platforms=tuple((title, values) for key, title in (
            ('platform_tags', 'Tags'), ('tags', 'Additional tags'),
            ('platforms_proposed', 'Proposed platforms'), ('platforms_approved', 'Approved platforms'),
            ('platforms_supported', 'Supported platforms'), ('platforms_verified', 'Verified platforms'))
            if (values := _values(meta, key))),
        tasks=checklist_tasks(body), links=recorded_links(meta), children=tuple(children),
        raw=raw, archived=bool(archived))


def _label(text, role='body', *, name=None, tone=None, selectable=False, wrap=True):
    label = QLabel(str(text))
    if name:
        label.setObjectName(name)
    label.setProperty('inspectorText', role)
    if tone:
        label.setProperty('inspectorTone', tone)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    label.setMinimumWidth(0)
    # Setting a new size policy can clear QLabel's height-for-width flag.
    # Preserve it explicitly so narrow cards allocate room for wrapped text.
    policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    policy.setHeightForWidth(wrap)
    label.setSizePolicy(policy)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                      Qt.TextInteractionFlag.TextSelectableByKeyboard)
    return label


def _card(role='card', margins=(13, 11, 13, 11), spacing=7):
    frame = QFrame()
    frame.setProperty('inspectorRole', role)
    frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    frame.setMinimumWidth(0)
    box = QVBoxLayout(frame)
    box.setContentsMargins(*margins)
    box.setSpacing(spacing)
    return frame, box


def _heading(layout, text):
    layout.addWidget(_label(text, 'heading'))


def _clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def _metric(title, value, *, name=None, hint='', tone=None):
    frame, layout = _card('metric', (10, 7, 10, 7), 3)
    layout.addWidget(_label(title.upper(), 'caption'))
    layout.addWidget(_label(value, 'value', name=name, tone=tone, selectable=True))
    if hint:
        layout.addWidget(_label(hint, 'caption'))
    layout.addStretch()
    return frame


def _link_card(groups, title='Important links'):
    frame, layout = _card()
    _heading(layout, title)
    if not groups:
        layout.addWidget(_label('No links or result artifacts recorded.', 'caption'))
        return frame
    for category, rows in groups.items():
        layout.addWidget(_label(category, 'group'))
        for label, value, external in rows:
            if external:
                parsed = urlsplit(value)
                destination = parsed.hostname or ''
                if label == destination and parsed.path not in ('', '/'):
                    destination += parsed.path
                name = label if label != parsed.hostname else destination
                if len(name) > 105:
                    name = name[:102] + '…'
                link = _label('', selectable=True, name='inspectorLink')
                link.setTextFormat(Qt.TextFormat.RichText)
                link.setText(f'<a style="color:{GOLD};" href="{html.escape(value, quote=True)}">'
                             f'{html.escape(name)}</a>')
                link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
                link.setOpenExternalLinks(True)
                link.setToolTip(html.escape(value))
                layout.addWidget(link)
            else:
                layout.addWidget(_label(label + ' · ' + value, 'body', selectable=True))
    return frame



class ResponsiveGrid(QLayout):
    """Equal-width cards that reflow instead of imposing a wide minimum size.

    The minimum width is a single item. Height-for-width is calculated from
    the same geometry used to place the items, including native style hints.
    This lets a widget-resizable scroll area fit narrow Windows viewports
    without hiding a scrollbar or clipping wrapped text.
    """

    def __init__(self, columns, cell_width, spacing=8):
        super().__init__()
        self._items = []
        self._columns = tuple(columns)
        self._cell_width = cell_width
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self.invalidate()
            return item
        return None

    def expandingDirections(self):
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self):
        return True

    def minimumSize(self):
        margins = self.contentsMargins()
        width = max((item.minimumSize().width() for item in self._items), default=0)
        height = max((item.minimumSize().height() for item in self._items), default=0)
        return QSize(width + margins.left() + margins.right(),
                     height + margins.top() + margins.bottom())

    def sizeHint(self):
        margins = self.contentsMargins()
        columns = min(self._columns[0], max(1, len(self._items)))
        cell = max(self._cell_width,
                   max((item.minimumSize().width() for item in self._items), default=0))
        width = columns * cell + (columns - 1) * self.spacing() + margins.left() + margins.right()
        return QSize(width, self.heightForWidth(width))

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, max(0, width), 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect, apply):
        margins = self.contentsMargins()
        gap = max(0, self.spacing())
        items = [item for item in self._items if not item.isEmpty()]
        width = max(0, rect.width() - margins.left() - margins.right())
        cell = max(self._cell_width,
                   max((item.minimumSize().width() for item in items), default=0))
        columns = next((n for n in self._columns
                        if n <= len(items) and n * cell + (n - 1) * gap <= width), 1)
        available = max(0, width - (columns - 1) * gap)
        base, extra = divmod(available, columns)
        widths = [base + int(index < extra) for index in range(columns)]
        y = rect.y() + margins.top()
        for start in range(0, len(items), columns):
            row = items[start:start + columns]
            heights = []
            for index, item in enumerate(row):
                preferred = item.heightForWidth(widths[index]) if item.hasHeightForWidth() else -1
                heights.append(max(item.minimumSize().height(),
                                   preferred if preferred >= 0 else item.sizeHint().height()))
            height = max(heights, default=0)
            if apply:
                x = rect.x() + margins.left()
                for index, item in enumerate(row):
                    item.setGeometry(QRect(x, y, widths[index], height))
                    x += widths[index] + gap
            y += height + gap
        if items:
            y -= gap
        return y - rect.y() + margins.bottom()


class TaskSection(QFrame):
    """Search and page recorded checklists instead of constructing an essay."""
    PAGE_SIZE = 10

    def __init__(self, tasks, previous=None):
        super().__init__()
        self.setProperty('inspectorRole', 'card')
        self.setObjectName('inspectorTasks')
        self.setMinimumWidth(0)
        self.tasks = tasks
        self.mode, query, self.limit = previous or ('remaining', '', self.PAGE_SIZE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 11, 13, 11)
        layout.setSpacing(7)
        _heading(layout, 'Tasks')
        count_done = sum(task.done for task in tasks)
        count_remaining = len(tasks) - count_done
        self.buttons = QButtonGroup(self)
        self.buttons.setExclusive(True)
        tabs = ResponsiveGrid((2, 1), 112, 5)
        self.filters = {}
        for mode, label, count in (('remaining', 'Remaining', count_remaining), ('completed', 'Completed', count_done)):
            button = QToolButton()
            button.setText(f'{label} ({count})')
            button.setAccessibleName(label + ' tasks')
            button.setObjectName('inspectorTask' + label)
            button.setProperty('inspectorFilter', True)
            button.setCheckable(True)
            button.setChecked(mode == self.mode)
            button.clicked.connect(lambda checked=False, chosen=mode: self._choose(chosen))
            self.buttons.addButton(button)
            self.filters[mode] = button
            tabs.addWidget(button)
        layout.addLayout(tabs)
        self.search = QLineEdit(query)
        self.search.setMinimumWidth(0)
        self.search.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.search.setObjectName('inspectorTaskSearch')
        self.search.setAccessibleName('Search project checklist')
        self.search.setPlaceholderText('Find a task or section…')
        self.search.textChanged.connect(self._search)
        self.search.setVisible(bool(tasks))
        layout.addWidget(self.search)
        self.results = QVBoxLayout()
        self.results.setSpacing(6)
        layout.addLayout(self.results)
        self.count = _label('', 'caption', name='inspectorTaskCount')
        layout.addWidget(self.count)
        self.more = QPushButton('Show more tasks')
        self.more.setObjectName('inspectorMoreTasks')
        self.more.clicked.connect(self._more)
        layout.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self._render()

    def state(self):
        return self.mode, self.search.text(), self.limit

    def _choose(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.limit = self.PAGE_SIZE
            self._render()

    def _search(self, *_):
        self.limit = self.PAGE_SIZE
        self._render()

    def _more(self):
        self.limit += self.PAGE_SIZE
        self._render()

    def _render(self):
        _clear(self.results)
        query = self.search.text().strip().casefold()
        done = self.mode == 'completed'
        matches = [task for task in self.tasks if task.done == done and
                   (not query or query in (task.group + ' ' + task.text).casefold())]
        group = None
        for task in matches[:self.limit]:
            if task.group != group:
                group = task.group
                self.results.addWidget(_label(group, 'group', name='inspectorTaskGroup'))
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(8)
            marker = _label('✓' if done else '○', 'done' if done else 'pending', wrap=False)
            marker.setFixedWidth(16)
            marker.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            row_layout.addWidget(marker, 0, Qt.AlignmentFlag.AlignTop)
            text = _label(task.text, 'task', name='inspectorTaskText', selectable=True)
            row_layout.addWidget(text, 1)
            self.results.addWidget(row)
        if not matches:
            message = ('No matching tasks.' if query else
                       'No completed tasks recorded.' if done else
                       'No remaining checklist items recorded. See the next action for guidance.')
            self.results.addWidget(_label(message, 'caption'))
        self.count.setText(f'Showing {min(self.limit, len(matches))} of {len(matches)}')
        self.count.setVisible(bool(matches))
        self.more.setVisible(len(matches) > self.limit)


class ProjectInspector(QWidget):
    """Two independently scrollable dashboard pages hosted by the workspace."""

    def __init__(self, page):
        super().__init__()
        if page not in ('progress', 'overview'):
            raise ValueError('Unknown inspector page.')
        self.page = page
        self.data = None
        self.task_section = None
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet(STYLE)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(10)

    def set_record(self, data):
        if data == self.data:
            return
        previous = (self.task_section.state() if self.task_section and self.data and
                    self.data['id'] == data['id'] else None)
        self.data = data
        self.task_section = None
        _clear(self._layout)
        if self.page == 'progress':
            self._progress(previous)
        else:
            self._overview()
        self._layout.addStretch()

    def _progress(self, previous):
        data = self.data
        hero, box = _card()
        headline = QHBoxLayout()
        headline.setSpacing(12)
        percent = _label(f"{data['percent']}%", 'percentage', name='inspectorOverallPercent', wrap=False)
        percent.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        headline.addWidget(percent, 0)
        state = QVBoxLayout()
        state.setSpacing(3)
        state.addWidget(_label('THIS PROJECT · OVERALL PROGRESS', 'caption'))
        estimate = ('Completion recorded' if data['phase'] == 'complete' else
                    'Estimated from phase progress' if data['measured'] else 'Phase baseline · current phase estimate missing')
        state.addWidget(_label(estimate, 'value', name='inspectorEstimate'))
        headline.addLayout(state, 1)
        box.addLayout(headline)
        bar = QProgressBar()
        bar.setObjectName('inspectorProgress')
        bar.setAccessibleName('Estimated overall progress for this project')
        bar.setToolTip('Progress across this project’s phases; the working-project list may include nested projects.')
        bar.setRange(0, 100)
        bar.setValue(data['percent'])
        bar.setTextVisible(False)
        bar.setMinimumWidth(0)
        bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        box.addWidget(bar)
        title = ('Complete · ' + data['phase_title'] if data['number'] == 5 else
                 f"Phase {data['number']} of 4 · {data['phase_title']}")
        box.addWidget(_label(title, 'heading', name='inspectorCurrentPhase'))
        if data['phase_estimate'] is not None and data['number'] != 5:
            box.addWidget(_label(f"Current phase estimate: {data['phase_estimate']}%", 'caption'))
        stages = ResponsiveGrid((4, 2, 1), 100, 5)
        for i, name in enumerate(data['phase_names'], 1):
            stage, stack = _card('stage', (6, 5, 6, 5), 2)
            stage_state = ('complete' if data['number'] == 5 else 'current' if i == data['number']
                           else 'earlier' if i < data['number'] else 'upcoming')
            stage.setProperty('stageState', stage_state)
            stage.setObjectName(f'inspectorPhase{i}')
            stage.setToolTip(data['phase_full'][i - 1] + '\nEarlier phases do not imply independent verification.')
            stack.addWidget(_label(f'{i:02}', 'stageNumber'))
            stack.addWidget(_label(name, 'value'))
            stack.addWidget(_label(stage_state.capitalize(), 'caption'))
            stages.addWidget(stage)
        box.addLayout(stages)
        self._layout.addWidget(hero)

        next_card, next_box = _card('next')
        _heading(next_box, 'Next action')
        next_box.addWidget(_label(data['next_action'], name='inspectorNextAction', selectable=True))
        self._layout.addWidget(next_card)

        facts = ResponsiveGrid((2, 1), 140)
        hint, tone = _date_hint(data['due'], data['phase'])
        work_tone = 'warning' if data['work_state_raw'] == 'blocked' else None
        evidence_tone = 'positive' if data['evidence_raw'] in {'validated', 'verified'} else None
        priority_tone = 'gold' if data['priority'] == 'P1' else None
        for widget in (
                _metric('Deadline', data['due'] or 'Not set', name='inspectorDeadline', hint=hint, tone=tone),
                _metric('Priority', data['priority'], name='inspectorPriority', tone=priority_tone),
                _metric('Work status', data['work_state'], name='inspectorWorkState', tone=work_tone),
                _metric('Commercial evidence', data['evidence'], name='inspectorEvidence', tone=evidence_tone)):
            facts.addWidget(widget)
        self._layout.addLayout(facts)
        self.task_section = TaskSection(data['tasks'], previous)
        self._layout.addWidget(self.task_section)
        if data['links']:
            self._layout.addWidget(_link_card(data['links']))

    def _overview(self):
        data = self.data
        card, layout = _card()
        _heading(layout, 'Project description')
        if data['archived']:
            layout.addWidget(_label('Preserved historical record · review evidence before restoring.', 'caption'))
        layout.addWidget(_label(data['description'], name='inspectorDescription', selectable=True))
        if data['shortened']:
            layout.addWidget(_label('Excerpt · the full description is in the project record.', 'caption'))
        self._layout.addWidget(card)

        grid = ResponsiveGrid((2, 1), 140)
        entries = [('Project ID', data['id']), ('Niche', data['niche'] or 'Not recorded'),
                   ('Created', data['created'] or 'Not recorded'), ('Last reviewed', data['updated'] or 'Not recorded')]
        if isinstance(data['effort'], (int, float)) and not isinstance(data['effort'], bool):
            entries.append(('Estimated effort', f"{data['effort']:g} hours"))
        for title, value in entries:
            grid.addWidget(_metric(title, value))
        self._layout.addLayout(grid)

        platforms, platform_box = _card()
        _heading(platform_box, 'Platforms and tags')
        if not data['platforms']:
            platform_box.addWidget(_label('No platforms or tags recorded.', 'caption'))
        for title, values in data['platforms']:
            platform_box.addWidget(_label(title, 'caption'))
            platform_box.addWidget(_label(' · '.join(values), 'value', selectable=True))
        self._layout.addWidget(platforms)
        self._layout.addWidget(_link_card(data['links']))

        if data['children']:
            outcomes, outcome_box = _card()
            _heading(outcome_box, 'Completed subprojects')
            for child in data['children']:
                outcome_box.addWidget(_label(child.get('title', child.get('id', 'Project')), 'group'))
                if child.get('description'):
                    outcome_box.addWidget(_label(child['description'], selectable=True))
                links = recorded_links(child)
                if links:
                    outcome_box.addWidget(_link_card(links, 'Retained links'))
            self._layout.addWidget(outcomes)

        source, source_box = _card()
        _heading(source_box, 'Project record')
        source_box.addWidget(_label('Full research, specifications, evidence and historical notes remain available on demand.', 'caption'))
        button = QPushButton('Read full record…')
        button.setObjectName('inspectorReadRecord')
        button.clicked.connect(self._show_record)
        source_box.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        self._layout.addWidget(source)

    def _show_record(self):
        if not self.data:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Project record · ' + self.data['id'])
        dialog.resize(800, 640)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setAccessibleName('Complete project record')
        editor.setPlainText(self.data['raw'])
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
