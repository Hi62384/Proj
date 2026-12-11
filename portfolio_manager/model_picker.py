"""Consistent model controls for persistent AI workspaces."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

EFFORTS = (("Default effort", ""), ("Minimal", "minimal"), ("Low", "low"),
           ("Medium", "medium"), ("High", "high"), ("Extra high", "xhigh"))


class ModelPicker:
    def __init__(self, model, effort, catalog):
        self.model, self.effort, self.catalog = model, effort, catalog
        self.generation = None
        self.models = {}
        self.preferences = {}
        self.restoring = False
        self.scope = None
        model.setEditable(False)
        model.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        model.setMinimumContentsLength(8)
        model.clear()
        model.addItem("Codex default", "")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.retry = QPushButton("Refresh")
        self.retry.setToolTip('Refresh available Codex models')
        self.retry.clicked.connect(lambda: catalog.refresh(force=True))
        model.currentIndexChanged.connect(self._efforts)
        model.activated.connect(self._save)
        effort.activated.connect(self._save)
        self._efforts()

    def set_scope(self, scope):
        if scope == self.scope:
            return
        self.scope = scope
        self._restore()

    def _save(self, *_):
        value = (self.model.currentData() or '', self.effort.currentData() or '')
        self.preferences[self.scope] = value
        if hasattr(self.catalog, 'save_preference'):
            self.catalog.save_preference(self.scope, *value)

    def _restore(self):
        model, effort = self.preferences.get(self.scope, ('', ''))
        if hasattr(self.catalog, 'preference'):
            model, effort = self.catalog.preference(self.scope)
        # Do not overwrite a saved choice simply because discovery is pending.
        with QSignalBlocker(self.model):
            self.model.setCurrentIndex(max(0, self.model.findData(model)))
        self._efforts()
        with QSignalBlocker(self.effort):
            self.effort.setCurrentIndex(max(0, self.effort.findData(effort)))

    def _efforts(self, *_):
        previous = self.effort.currentData()
        allowed = self.models.get(self.model.currentData())
        with QSignalBlocker(self.effort):
            self.effort.clear()
            for label, value in EFFORTS:
                if not value or allowed is None or value in allowed:
                    self.effort.addItem(label, value)
            self.effort.setCurrentIndex(max(0, self.effort.findData(previous)))

    def refresh(self):
        state, models, error, generation = self.catalog.snapshot()
        if generation == self.generation:
            return
        self.generation = generation
        self.models = models
        with QSignalBlocker(self.model):
            self.model.clear()
            self.model.addItem("Codex default", "")
            for model in models:
                self.model.addItem(model, model)
        self._restore()
        self.retry.setEnabled(state != "loading")
        self.status.setText({"idle": "", "loading": "Loading Codex models…",
                             "failed": "Model discovery failed: " + error,
                             "ready": "" if models else "No selectable models returned; using Codex default."}[state])
        self.status.setVisible(bool(self.status.text()))
