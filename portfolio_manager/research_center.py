"""Owner-facing research workspace. Discovery creates proposals only."""
import json

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSpinBox, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from .research_library import FACTORS, FORECAST, KINDS, STATES, compact

PAGES = ('Discover opportunities', 'Opportunity database', 'Research library', 'Market trends',
         'Competitors', 'Sources', 'Lessons learned', 'Predictions vs results', 'Research history',
         'Research settings')
PREFIX = 'business_portfolio/niches/'


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def display(values):
    lines = []
    for field, value in values.items():
        label = field.replace('_',' ').capitalize().replace(' cad',' CAD').replace(' pct',' %')
        if isinstance(value,list):
            value = ', '.join(v.replace('_',' ') for v in value) or 'None'
        if isinstance(value,dict):
            value = f"{value['forecast']} forecast, {value['actual']} observed ({value['delta']:+g})"
        lines.append(f'{label}    {value}')
    return '\n'.join(lines)


def button(layout, text, action):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(lambda: action())
    layout.addWidget(b)
    return b


def hint(layout, text):
    label = QLabel(text)
    label.setWordWrap(True)
    layout.addWidget(label)
    return label


def combo(values):
    box = QComboBox()
    box.addItems(values)
    return box


class ResearchCenter(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.jobs = window.host.research
        self.lib = self.jobs.library
        self.setWindowTitle('Portfolio Manager · Research')
        area = window.screen().availableGeometry()
        self.resize(min(1120, area.width()-40), min(710, area.height()-80))
        layout = QHBoxLayout(self)
        self.menu = QListWidget()
        self.menu.addItems(PAGES)
        self.menu.setFixedWidth(225)
        self.menu.setWordWrap(True)
        self.menu.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.menu.setStyleSheet('QListWidget::item { padding: 8px 4px; } QListWidget::item:selected { color: #edc477; background: #30496d; }')
        layout.addWidget(self.menu)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        discovery, browser, settings = QWidget(), QWidget(), QWidget()
        for page in (discovery, browser, settings):
            self.stack.addWidget(page)
        form = QVBoxLayout(discovery)
        hint(form, 'Discover opportunities · Start with a customer problem or leave the brief open.')
        self.scope = QComboBox()
        form.addWidget(self.scope)
        self.brief = QPlainTextEdit()
        self.brief.setPlaceholderText('Who needs help? What should the research challenge or revisit?')
        form.addWidget(self.brief, 1)
        self.limits = hint(form, '')
        actions = QHBoxLayout()
        form.addLayout(actions)
        self.depth = combo(['Standard', 'Deep'])
        actions.addWidget(self.depth)
        self.start = button(actions, 'Start research', self.launch)
        self.stop = button(actions, 'Stop', lambda: self.call(self.jobs.stop, self.scope.currentData()))
        self.resume = button(actions, 'Resume', lambda: self.call(self.jobs.resume, self.scope.currentData()))
        hint(form, 'Standard runs discovery and independent verification. Deep adds six specialist passes and uses more quota. Review proposed records before creation.')
        self.status = QPlainTextEdit(readOnly=True)
        form.addWidget(self.status, 2)
        self.review = button(form, 'Review proposal', self.decide)
        self.timer = QTimer(self)
        self.timer.setInterval(1800)
        self.timer.timeout.connect(self.poll)
        self.scope.currentIndexChanged.connect(self.poll)

        panel = QVBoxLayout(browser)
        toolbar = QHBoxLayout()
        panel.addLayout(toolbar)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Filter by topic, niche, source, status or metric')
        toolbar.addWidget(self.search)
        self.search.textChanged.connect(self.filter)
        button(toolbar, 'Refresh', self.reload)
        button(toolbar, 'Add finding', self.add)
        self.description = hint(panel, '')
        split = QSplitter(Qt.Orientation.Vertical)
        panel.addWidget(split, 1)
        self.items = QListWidget()
        self.items.setSpacing(3)
        self.items.setWordWrap(True)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.currentRowChanged.connect(self.describe)
        self.detail = QPlainTextEdit(readOnly=True)
        split.addWidget(self.items)
        split.addWidget(self.detail)
        actions = QHBoxLayout()
        panel.addLayout(actions)
        self.recheck = button(actions, 'Investigate', self.investigate)
        self.update = button(actions, 'Update finding', lambda: self.add(self.current()))
        self.measure = button(actions, 'Record results', lambda: self.add(self.current(), True))
        self.share = button(toolbar, 'Share', self.toggle_share)
        self.approval = button(actions, 'Review proposal', self.decide)
        config = QVBoxLayout(settings)
        controls = QFormLayout()
        config.addLayout(controls)
        self.default = combo(['Standard', 'Deep'])
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.count = QSpinBox()
        self.count.setRange(0, 30)
        controls.addRow('Default research depth', self.default)
        controls.addRow('Recheck after (days)', self.days)
        controls.addRow('Prior findings per run', self.count)
        hint(config, 'Zero disables automatic recall. New research can reuse prior AI leads in the same scope. Owner notes, measured lessons and cross-scope excerpts need explicit sharing. Sharing includes Portfolio chat and enabled managers. Revocation affects future snapshots only. Scheduled reviews keep their existing limits.')
        button(config, 'Save settings', self.configure)
        config.addStretch()
        self.visible_rows = []
        self.data = []
        self.describe()
        self.menu.currentRowChanged.connect(self.reload)

    def open_center(self):
        if not self.lib.available:
            QMessageBox.warning(self, 'Research', 'Private controller storage outside the repository is required.')
            return
        settings = self.lib.preferences()
        self.default.setCurrentText(settings['depth'])
        self.depth.setCurrentText(settings['depth'])
        self.days.setValue(settings['freshness'])
        self.count.setValue(settings['recall'])
        self.scope.clear()
        self.scope.addItem('Entire portfolio', '.')
        selection = (self.window.workspace_state or {}).get('selection') or ''
        records, niches = self.window.host.coordinator._catalog()
        self.projects = sorted(records)
        for niche in niches:
            if niche.get('parent'):
                path = PREFIX + niche['path']
                self.scope.addItem(niche['title'], path)
                if selection == path or selection.startswith(path + '/'):
                    self.scope.setCurrentIndex(self.scope.count()-1)
        self.menu.setCurrentRow(0)
        self.poll()
        self.show()
        self.raise_()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def configure(self):
        self.lib.configure(self.default.currentText(), self.days.value(), self.count.value())
        self.depth.setCurrentText(self.default.currentText())
        self.menu.setCurrentRow(0)

    def call(self, fn, *args, **kwargs):
        try:
            fn(*args, **kwargs)
            self.reload()
        except (ValueError, RuntimeError, OSError) as exc:
            QMessageBox.warning(self, 'Research', str(exc))

    def launch(self):
        self.call(self.jobs.start_discovery, self.scope.currentData(), review=True,
                  instructions=self.brief.toPlainText(), budget=self.window.research_budget.text().strip(),
                  days=int(self.window.project_days.text()) if self.window.project_days.text().isdecimal() and len(self.window.project_days.text()) <= 6 else 0,
                  depth=self.depth.currentText())

    def poll(self):
        if not self.scope.currentData() or self.stack.currentIndex():
            return
        self.limits.setText(f'Planning ceiling CAD {self.window.research_budget.text()} · Project limit {self.window.project_days.text()} days')
        self.job = self.jobs.latest(self.scope.currentData()) or {}
        status = self.job.get('status')
        active = status in ('queued', 'running')
        self.start.setEnabled(not active and status != 'awaiting approval')
        self.stop.setEnabled(active)
        self.resume.setEnabled(status in ('failed', 'interrupted'))
        self.review.setVisible(status == 'awaiting approval')
        value = '\n\n'.join(str(self.job[k]) for k in ('status','detail','activity','progress','report')
                             if self.job.get(k)) or 'No research yet in this scope.'
        if value != self.status.toPlainText():
            self.status.setPlainText(value)

    def decide(self):
        job = self.job if self.menu.currentRow() == 0 else self.current()
        scope, ident = job['scope'], job['id']
        dialog = QDialog(self)
        dialog.resize(820, 610)
        layout = QVBoxLayout(dialog)
        hint(layout, 'Review the full proposal. Approval applies local changes under the existing worker settings.')
        view = QPlainTextEdit(readOnly=True)
        view.setPlainText(self.jobs.full_proposal(scope, ident))
        layout.addWidget(view)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        button(actions, 'Cancel', dialog.reject)
        button(actions, 'Reject proposal', lambda: dialog.done(2))
        button(actions, 'Approve proposal', dialog.accept)
        result = dialog.exec()
        if result:
            self.call(self.jobs.decide_creation, scope, ident, result == 1)

    def reload(self):
        page = self.menu.currentRow()
        self.stack.setCurrentIndex(0 if page == 0 else 2 if page == 9 else 1)
        if page in (0, 9):
            self.poll()
            return
        self.rows = self.lib.rows()
        self.measured = {r['forecast']: r for r in self.lib.results()}
        self.data = self.rows
        description = 'Private observations · Select a finding to inspect its evidence and history.'
        if page == 1:
            self.data = self.lib.opportunities(self.rows)
            description = '30-day expected profit per owner hour · Revenue × success chance × adjustment, less costs. Adjustment starts after three distinct measured ideas in this scope and niche. Quality breaks ties.'
        elif page == 3:
            self.data = [r for r in self.rows if r['kind'] in ('Trend','Demand','Platform','Competitor')]
            description = 'Compare successive observations with the same title, type and niche. Check units before interpreting a change.'
        elif page == 4:
            self.data = [r for r in self.rows if r['kind']=='Competitor']
        elif page == 5:
            self.data = self.lib.sources(self.rows)
            description = 'Opened means a page was accessed. It does not establish the accuracy of a claim. Check original sources and independent corroboration.'
        elif page == 6:
            self.data = [r for r in self.rows if r['kind']=='Lesson']
        elif page == 7:
            self.data = [r for r in self.rows if r['kind']=='Opportunity' and r['metrics']]
            description = 'Select the original forecast and record observed results. Blank metrics remain unknown.'
        elif page == 8:
            self.data = self.lib.history()
        self.description.setText(description)
        self.filter()

    def filter(self):
        self.items.clear()
        terms = self.search.text().casefold().split()
        self.visible_rows = [r for r in self.data if all(t in str(r).casefold() for t in terms)]
        for r in self.visible_rows:
            if 'kind' in r:
                rate = r.get('score', {}).get('cad_per_hour')
                label = f"{r['stamp'][:10]} · {r['state'] or r['kind']} · {r['title']}"
                if rate is not None:
                    label = f'CAD {rate:.2f}/h · ' + label
                if r['id'] in self.measured:
                    label += ' · Measured'
                if r['shared']:
                    label += ' · Shared'
            elif 'scope' in r:
                label = f"{r['updated_at'][:10]} · {r['status']} · {r['scope']}"
            else:
                label = f"{r['status']} · {r['opened']} · {r['url']}"
            self.items.addItem(label)
        self.items.setCurrentRow(0)
        if not self.visible_rows:
            self.describe()

    def current(self):
        i = self.items.currentRow()
        return self.visible_rows[i] if i >= 0 else {}

    def describe(self):
        r = self.current()
        self.approval.setVisible(r.get('status') == 'awaiting approval')
        self.recheck.setVisible('url' in r)
        self.update.setVisible('kind' in r)
        self.measure.setVisible(bool(r.get('kind') == 'Opportunity' and r['metrics'] and r['id'] not in self.measured))
        self.share.setVisible('kind' in r)
        self.share.setText('Revoke sharing' if r.get('shared') else 'Review sharing')
        if not r:
            text = ('No matching research.' if self.search.text().strip() else
                    'No entries yet. Start a discovery run or add a finding to the library.')
        elif 'kind' not in r:
            text = self.lib.run_text(r['id']) if 'scope' in r else pretty(r)
        else:
            text = '\n'.join((r['title'], r['niche'], r['stamp'], r['stage'], r['url'],
                              'Page opened' if r['opened'] else 'No confirmed open', '', r['detail']))
            if 'comparison' in r:
                text += '\n\nForecast and result\n' + display(r['comparison'])
            if r['metrics']:
                text += '\n\nMetrics\n' + display(r['metrics'])
            if r.get('project'):
                text += '\nLinked record    ' + r['project']
            if 'score' in r:
                text += f"\n\nScore · {r['sample']} measured ideas\n" + display(r['score'])
            result = self.measured.get(r['id'])
            if result:
                text += '\n\nMeasured\n' + display(result['actual']) + '\n' + result['evidence'] + '\n' + result['lesson']
                text += '\nObserved minus forecast\n' + display({k:round(v-result['metrics'][k],5)
                    for k,v in result['actual'].items() if k in result['metrics']})
            older = iter(self.rows)
            next((x for x in older if x['id']==r['id']), None)
            prior = [x for x in older if x['subject']==r['subject']]
            if prior:
                text += '\n\nChange since ' + prior[0]['stamp'] + '\n' + display({k:round(v-prior[0]['metrics'][k],5)
                    for k,v in r['metrics'].items() if k in prior[0]['metrics']})
                for old in prior[:12]:
                    text += '\n\n' + old['stamp'] + ' ' + old['state'] + '\n' + old['detail'][:500]
        self.detail.setPlainText(text)

    def toggle_share(self):
        r = self.current()
        if not r['shared']:
            msg = QMessageBox(self)
            msg.setTextFormat(Qt.TextFormat.PlainText)
            msg.setText('Share this excerpt with Portfolio chat and other research scopes including autonomous managers?\n' +
                        pretty(compact(r, self.days.value())))
            msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            msg.setDefaultButton(QMessageBox.StandardButton.Cancel)
            if msg.exec() != QMessageBox.StandardButton.Yes:
                return
        self.call(self.lib.share, r['id'], not r['shared'])

    def investigate(self):
        r = self.current()
        scope = r.get('scope')
        if scope != '.':
            scope = PREFIX + r.get('niche','')
        self.scope.setCurrentIndex(max(0,self.scope.findData(scope)))
        self.brief.setPlainText('Recheck this public lead and look for contrary evidence, changes and alternatives.\n'
                                + r.get('title','') + '\n' + r['url'])
        self.menu.setCurrentRow(0)

    def add(self, row=None, actual=False):
        r = row or {}
        dialog = QDialog(self)
        dialog.setWindowTitle('Record results' if actual else 'Save private finding')
        dialog.resize(640, 650)
        layout = QVBoxLayout(dialog)
        hint(layout, 'First 30 days · CAD costs include marketing. Separate owner and maintenance hours. Success is a percentage (observed 0 or 100). Leave unknowns blank. Ratings use 0–5.')
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        form = QFormLayout(content)
        kind = combo(KINDS)
        kind.setCurrentText(r.get('kind','Opportunity'))
        title = QLineEdit(r.get('title',''))
        niche = combo(['']+[self.scope.itemData(i)[len(PREFIX):] for i in range(1,self.scope.count())])
        niche.setCurrentText(r.get('niche',self.scope.currentData().removeprefix(PREFIX)))
        status = combo([s for s in STATES if s not in ('Verified','Converted','Completed')])
        status.setCurrentText(r.get('state',''))
        source = QLineEdit(r.get('url',''))
        project = combo(['']+self.projects)
        project.setCurrentText(r.get('project',''))
        evidence = QPlainTextEdit()
        lesson = QPlainTextEdit()
        if actual:
            form.addRow('Forecast', QLineEdit(r['title'],readOnly=True))
            form.addRow('Evidence', evidence)
            form.addRow('Lesson', lesson)
        else:
            for label, field in [('Type',kind),('Title',title),('Subniche',niche)]:
                form.addRow(label,field)
                field.setEnabled(not row)
            form.addRow('Evidence or decision reason', evidence)
            form.addRow('Source URL',source)
            if r.get('state') not in ('Verified','Converted','Completed'):
                form.addRow('Opportunity status', status)
            else:
                status.addItem(r['state'])
                status.setCurrentText(r['state'])
        form.addRow('Linked project', project)
        fields = {}
        if actual:
            start = QLineEdit(r['stamp'][:10])
            form.addRow('Period start YYYY-MM-DD',start)
            def prefill():
                if not project.currentText():
                    raise ValueError('Choose the project to measure first.')
                suggested, observations = self.lib.measured(project.currentText(), start.text())
                for key,value in suggested.items():
                    if not fields[key].text():
                        fields[key].setText(str(value))
                evidence.setPlainText(evidence.toPlainText() + f'\nLedger review {project.currentText()} from {start.text()}\n' + pretty(observations))
            button(form, 'Load logged totals and channel observations', lambda: self.call(prefill))
        for key in FORECAST + (() if actual else FACTORS+('price','volume')):
            field = fields[key] = QLineEdit()
            if key in r.get('metrics',{}):
                if actual:
                    field.setPlaceholderText('Forecast ' + str(r['metrics'][key]))
                else:
                    field.setText(str(r['metrics'][key]))
            form.addRow(key.replace('_',' ').capitalize(),field)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)
        def save():
            try:
                metrics = {k:float(v.text()) for k,v in fields.items() if v.text().strip()}
                link = project.currentText() or r.get('project','')
                if actual:
                    self.lib.compare(r['id'],metrics,evidence.toPlainText(),lesson.toPlainText(),link)
                else:
                    path = r.get('niche', niche.currentText())
                    self.lib.save(r.get('scope',PREFIX+path if path else '.'),path,kind.currentText(),title.text(),
                                  evidence.toPlainText(),url=source.text(), project=link, metrics=metrics,
                                  state=status.currentText() if kind.currentText()=='Opportunity' else '')
                dialog.accept()
            except ValueError as exc:
                QMessageBox.warning(dialog, 'Research', str(exc))
        buttons.accepted.connect(save)
        if dialog.exec():
            self.reload()
