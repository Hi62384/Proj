"""Read-only cross-platform staging. Revalidate every binding before review."""
import json
import sqlite3
from functools import partial

from .delivery_context import project_delivery_context, task_delivery_context


def destinations(host, account):
    for row in host.schedules.projects(account).values():
        phase = row.get('project_phase')
        if phase in ('working_phase_3', 'working_phase_4'):
            yield (row['title'], partial(project_delivery_context, host, 'business_portfolio/' + row['path']))
    for row in host.franchise_tasks.list_all():
        if (row['account_id'] == account and row['phase'] == 'release'
                and json.loads(row['plan'])['delivery'] == 'external'):
            yield (row['title'], partial(task_delivery_context, host, account, row['id']))


def checked(provider, account, snapshot):
    scope = provider()
    if scope['account'] != account or scope != snapshot:
        raise ValueError('Delivery changed. Reopen the publishing queue to review it again.')
    return scope


def stage(host, account):
    ready, waiting = [], []
    for title, provider in destinations(host, account):
        try:
            scope = provider()
            if scope['account'] != account:
                continue
            target = scope['target']
            label = (f"{target['platform']} ({target['host']}) - {scope['title']}\n"
                     + ', '.join(f['name'] for f in scope['files']))
            ready.append((label, partial(checked, provider, account, scope)))
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
            waiting.append((title + ' - ' + str(exc), None))
    return ready + waiting


def show_queue(window, account):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QListWidget, QLabel, QPushButton
    dialog = QDialog(window)
    dialog.resize(680, 420)
    dialog.setWindowTitle('Publishing queue')
    layout = QVBoxLayout(dialog)
    info = QLabel('Checking verified files and the next destination for each record...')
    info.setTextFormat(Qt.TextFormat.PlainText)
    info.setWordWrap(True)
    layout.addWidget(info)
    items = QListWidget()
    items.setWordWrap(True)
    items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    layout.addWidget(items)
    button = QPushButton('Review selected delivery in browser')
    button.setEnabled(False)
    layout.addWidget(button)
    rows = []
    job = window._pool.submit(stage, window.host, account)
    timer = QTimer(dialog)

    def available(index):
        button.setEnabled(0 <= index < len(rows) and rows[index][1] is not None)

    def poll():
        if window._closing or window.manager_panel.account != account:
            dialog.reject()
        elif job.done():
            timer.stop()
            try:
                rows.extend(job.result())
            except Exception as exc:
                info.setText(str(exc))
                return
            info.setText('Review each destination separately. After verified delivery, reopen for the next platform.'
                         if rows else 'No pending deliveries.')
            items.addItems([label for label, _ in rows])
            items.setCurrentRow(0)

    items.currentRowChanged.connect(available)
    button.clicked.connect(dialog.accept)
    timer.timeout.connect(poll)
    timer.start(150)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    timer.stop()
    job.cancel()
    index = items.currentRow()
    dialog.deleteLater()
    if (accepted and not window._closing and window.manager_panel.account == account
            and 0 <= index < len(rows) and rows[index][1]):
        window._open_delivery_browser(rows[index][1])
