"""Shared compact model/effort picker; selections are persisted per conversation."""
from PySide6.QtCore import QSettings, QSignalBlocker
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QSizePolicy, QWidget


class ModelCombo(QComboBox):
    def __init__(self, provider):
        super().__init__()
        self.provider = provider

    def showPopup(self):
        if self.provider:
            self.provider.request_model_catalog(retry=True)
        super().showPopup()


class ChatModels(QWidget):
    def __init__(self, provider=None):
        super().__init__()
        self.provider = provider
        self.scope = None
        self.settings = None if provider is None else QSettings(
            str(provider.coordinator.db_path.parent / 'chat-preferences.ini'), QSettings.Format.IniFormat)
        self._catalog = None
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.model = ModelCombo(provider)
        self.model.setEditable(True)
        self.model.setAccessibleName('Codex model')
        self.model.setMinimumContentsLength(10)
        self.model.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model.setMaximumWidth(250)
        self.effort = QComboBox()
        self.effort.setAccessibleName('Thinking effort')
        self.effort.setMaximumWidth(160)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.model)
        row.addWidget(self.effort)
        row.addStretch(1)
        layout.addWidget(self.status)
        self.sync()
        self.model.currentIndexChanged.connect(self._changed_model)
        self.model.lineEdit().editingFinished.connect(self._changed_model)
        self.effort.currentIndexChanged.connect(self._save)

    def values(self):
        index = self.model.currentIndex()
        if index >= 0 and self.model.currentText() == self.model.itemText(index):
            model = self.model.itemData(index) or ''
        else:
            model = self.model.currentText().strip()
        return dict(model_choice=model, effort=self.effort.currentData() or '')

    def set_scope(self, scope):
        if scope == self.scope:
            return
        self.scope = scope
        model = self.settings.value(scope + '/model', '') if self.settings and scope else ''
        effort = self.settings.value(scope + '/effort', '') if self.settings and scope else ''
        self._restore(model, effort)
        if scope and self.provider:
            self.provider.request_model_catalog()

    def _restore(self, model, effort):
        self._loading = True
        try:
            with QSignalBlocker(self.model):
                index = self.model.findData(model)
                if index >= 0:
                    self.model.setCurrentIndex(index)
                else:
                    self.model.setEditText(model)
            self._update_efforts(effort)
        finally:
            self._loading = False

    def _update_efforts(self, preferred):
        model = self.values()['model_choice']
        catalog = self._catalog or []
        entry = next((r for r in catalog if r['id'] == model), None)
        if entry is None and not model:
            entry = next((r for r in catalog if r.get('default')), None)
        allowed = entry['efforts'] if entry else ['low', 'medium', 'high', 'xhigh']
        names = {'minimal': 'Minimal', 'low': 'Low', 'medium': 'Medium',
                 'high': 'High', 'xhigh': 'Extra high'}
        with QSignalBlocker(self.effort):
            self.effort.clear()
            self.effort.addItem('Default effort', '')
            for value in allowed:
                if value in names:
                    self.effort.addItem(names[value], value)
            self.effort.setCurrentIndex(max(0, self.effort.findData(preferred)))

    def sync(self):
        catalog = list(self.provider.model_catalog) if self.provider else []
        if self.provider:
            status = self.provider.catalog_status
            self.status.setText('' if status == 'Connected model catalog' else status)
            self.status.setVisible(status != 'Connected model catalog')
            self.status.setToolTip(status)
        if catalog == self._catalog:
            return
        values = self.values() if self._catalog is not None else dict(model_choice='', effort='')
        self._catalog = catalog
        with QSignalBlocker(self.model):
            self.model.clear()
            self.model.addItem('Codex default', '')
            for entry in catalog:
                self.model.addItem(entry['label'], entry['id'])
        self._restore(values['model_choice'], values['effort'])

    def _changed_model(self, *_):
        if self._loading:
            return
        self._update_efforts(self.effort.currentData())
        self._save()

    def _save(self, *_):
        if self.settings and self.scope and not self._loading:
            for key, value in self.values().items():
                self.settings.setValue(self.scope + ('/model' if key == 'model_choice' else '/effort'), value)
            self.settings.sync()
