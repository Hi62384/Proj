"""Shared navy-and-gold palette for both Portfolio Manager surfaces.

Apply to the portfolio window/panel only, not the owner's other applications.
Preserve native keyboard, disabled, and focus affordances.
"""
from PySide6.QtGui import QColor, QPalette

NAVY = "#0b172b"
SURFACE = "#14243b"
RAISED = "#1d3350"
BORDER = "#e6c27a"
GOLD = "#e6c27a"
GOLD_HOVER = "#f1d598"
TEXT = "#f4f1e9"
MUTED = "#b8c6da"
SELECTED = "#304a70"
DANGER = "#ffb4a9"

COMMON_STYLE = """
QMainWindow, QDialog, QWidget#workspaceFrame, QWidget#portfolioManager {
    background: #0b172b; color: #f4f1e9;
}
QWidget#detailPageContent { background: #14243b; color: #f4f1e9; }
QCheckBox { color: #f4f1e9; background: transparent; }
QLabel { background: transparent; color: #f4f1e9; }
QLabel#working_project_estimate { color: #b8c6da; }
QLineEdit, QTreeWidget, QListWidget, QTableWidget, QPlainTextEdit, QTextEdit, QTextBrowser {
    background: #14243b; color: #f4f1e9; border: 1px solid #e6c27a;
    border-radius: 5px; padding: 5px;
    selection-background-color: #304a70; selection-color: #f4f1e9;
    alternate-background-color: #182b45;
}
QTreeWidget::item:selected, QListWidget::item:selected, QTableWidget::item:selected {
    background: #304a70; color: #f4f1e9;
}
QHeaderView::section { padding: 6px; background: #1d3350; color: #e6c27a; border: 0;
    border-bottom: 1px solid #e6c27a; }
QPushButton { background: #1d3350; color: #f4f1e9; border: 1px solid #e6c27a;
    border-radius: 5px; padding: 7px 12px; }
QPushButton:hover { background: #304a70; border-color: #e6c27a; }
QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1px solid #e6c27a;
}
QPushButton:pressed, QPushButton:checked { background: #304a70; border-color: #e6c27a; }
QPushButton[pmRole="primary"], QPushButton#primaryWorkerButton {
    background: #e6c27a; color: #0b172b; border-color: #e6c27a; font-weight: 600;
}
QPushButton[pmRole="primary"]:hover, QPushButton#primaryWorkerButton:hover {
    background: #f1d598; color: #0b172b; border-color: #f1d598;
}
QPushButton[pmRole="danger"], QPushButton#emergencyButton {
    background: #301f2d; color: #ffb4a9; border-color: #97505a; font-weight: 600;
}
QPushButton[pmRole="danger"]:hover, QPushButton#emergencyButton:hover {
    background: #492a37; border-color: #ffb4a9;
}
QPushButton:disabled, QPushButton[pmRole="primary"]:disabled,
QPushButton[pmRole="danger"]:disabled, QPushButton#primaryWorkerButton:disabled,
QPushButton#emergencyButton:disabled {
    background: #17263b; color: #91a1b8; border-color: #334560;
}
QLabel:disabled, QCheckBox:disabled, QComboBox:disabled { color: #91a1b8; }
QComboBox { background: #14243b; color: #f4f1e9; padding: 5px;
    border: 1px solid #e6c27a; border-radius: 4px; }
QComboBox QAbstractItemView { background: #14243b; color: #f4f1e9;
    border: 1px solid #e6c27a; selection-background-color: #304a70;
    selection-color: #f4f1e9; }
QTabWidget::pane { border: 1px solid #e6c27a; border-radius: 5px; background: #14243b; }
QTabBar::tab { background: #14243b; color: #b8c6da; padding: 8px 10px;
    border-bottom: 2px solid transparent; }
QTabBar::tab:selected { background: #1d3350; color: #e6c27a;
    border-bottom-color: #e6c27a; font-weight: 600; }
QTabBar::tab:hover { color: #e6c27a; }
QScrollArea { border: 0; background: transparent; }
QGroupBox { border: 1px solid #e6c27a; border-radius: 6px; margin-top: 11px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 8px; color: #e6c27a; }
QProgressBar { border: 1px solid #e6c27a; border-radius: 4px; min-height: 16px;
    text-align: center; background: #14243b; color: #f4f1e9; }
QProgressBar::chunk { background: #836129; border-radius: 3px; }
QMenu { background: #14243b; color: #f4f1e9; border: 1px solid #e6c27a; }
QMenu::item:selected { background: #304a70; color: #e6c27a; }
QToolTip { background: #1d3350; color: #f4f1e9; border: 1px solid #e6c27a; }
QSplitter::handle { background: #263b57; }
"""

WORKSPACE_STYLE = COMMON_STYLE + """
QWidget#workspaceFrame { font-family: "Segoe UI"; font-size: 10pt; }
"""

MANAGER_STYLE = COMMON_STYLE + """
QLabel#managerTitle { font-family: "Segoe UI"; font-size: 24px; font-weight: 700; color: #e6c27a; }
QLabel#managerSummary, QLabel#folderScope, QLabel#managerNotice { color: #b8c6da; }
QLabel#detailTitle { font-size: 19px; font-weight: 650; color: #e6c27a; }
QWidget#managerBar { background: #14243b; border: 1px solid #e6c27a; border-radius: 8px; }
"""


def apply_theme(widget, stylesheet=WORKSPACE_STYLE):
    """Set native control/document colors as well as the visible stylesheet."""
    palette = widget.palette()
    role = QPalette.ColorRole
    colors = {
        role.Window: NAVY, role.WindowText: TEXT,
        role.Base: SURFACE, role.AlternateBase: RAISED, role.Text: TEXT,
        role.Button: RAISED, role.ButtonText: TEXT, role.Highlight: SELECTED,
        role.HighlightedText: TEXT, role.Link: GOLD, role.LinkVisited: GOLD_HOVER,
        role.PlaceholderText: MUTED, role.ToolTipBase: RAISED, role.ToolTipText: TEXT,
        role.Mid: BORDER, role.Dark: NAVY, role.Light: RAISED,
    }
    for key, value in colors.items():
        palette.setColor(key, QColor(value))
    for key in (role.WindowText, role.Text, role.ButtonText, role.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor("#91a1b8"))
    widget.setPalette(palette)
    widget.setStyleSheet(stylesheet)


def primary(button):
    button.setProperty("pmRole", "primary")


def danger(button):
    button.setProperty("pmRole", "danger")
