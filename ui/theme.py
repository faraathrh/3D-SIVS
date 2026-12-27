# ================================================================================================
# FILE: ui/theme.py
# PURPOSE: single source of truth for colours and the Qt stylesheet (QSS, similar to CSS in web
# pages).
# Change a colour here and the whole application follows.
# ================================================================================================
"""Single source of truth for colours and the application stylesheet."""

# Colour palette: background, panels, borders, text, accent (blue), OK (green), BAD (red), WARN
# (amber).
BG = "#0d111a"
PANEL = "#141a28"
PANEL_ALT = "#192135"
BORDER = "#252f47"
TEXT = "#e7ecf6"
MUTED = "#8b97b1"
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6aa0ff"
OK = "#2fbf71"
BAD = "#ef4b5f"
WARN = "#f0a73a"

VIEW_TOP = "#1b2540"
VIEW_BOTTOM = "#0a0e17"
MESH_COLOR = "#9db8e8"
MONO = "Consolas, 'Cascadia Mono', Menlo, monospace"

# Maps a status kind to a colour: neutral, info, ok, bad, warn. Used by the verdict label and
# result tables.
STATE_COLORS = {"neutral": MUTED, "info": ACCENT, "ok": OK, "bad": BAD, "warn": WARN}

# The stylesheet. Selectors like QFrame#card or QPushButton#primary match widgets by their
# objectName,
# which is how each widget gets its look. The f-string inserts the palette colours above.
STYLESHEET = f"""
* {{ font-family: 'Segoe UI', 'Inter', 'Helvetica Neue', sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QToolTip {{ background: {PANEL_ALT}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#topbar {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#sidebar {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QScrollArea {{ background: transparent; border: none; }}
QFrame#guide {{ background: #13203a; border: 1px solid {ACCENT}; border-radius: 10px; }}
QLabel#guideTag {{ color: {ACCENT}; font-size: 11px; font-weight: 800; letter-spacing: 1.2px; }}
QLabel#guideText {{ font-size: 13px; }}
QFrame#sep {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: none; }}

QLabel {{ background: transparent; }}
QLabel#brand {{ font-size: 16px; font-weight: 700; letter-spacing: 1px; }}
QLabel#brandSub {{ color: {MUTED}; font-size: 11px; }}
QLabel#cardTitle {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; }}
QLabel#sectionLabel {{ color: {MUTED}; font-size: 10px; font-weight: 700; letter-spacing: 1.2px; padding: 8px 6px 2px 6px; }}
QLabel#fieldKey {{ color: {MUTED}; font-size: 12px; }}
QLabel#fieldVal {{ font-size: 12px; font-weight: 600; }}
QLabel#mono {{ font-family: {MONO}; font-size: 11px; color: {OK}; }}
QLabel#verdict {{ font-size: 26px; font-weight: 800; letter-spacing: 1px; }}
QLabel#verdictSub {{ color: {MUTED}; font-size: 12px; }}
QLabel#chip {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600; }}
QLabel#empty {{ color: {MUTED}; font-size: 14px; }}

QPushButton {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #566079; border-color: #1c2438; background: #101624; }}

QPushButton#nav {{ text-align: left; padding: 11px 14px; border: 1px solid transparent; background: transparent; font-weight: 600; }}
QPushButton#nav:hover {{ background: {PANEL_ALT}; border-color: {BORDER}; }}
QPushButton#nav[active="true"] {{ background: #1b2a4a; border-color: {ACCENT}; }}
QPushButton#nav:disabled {{ background: transparent; border-color: transparent; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 700; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#danger {{ color: {BAD}; border-color: #4a2530; }}
QPushButton#danger:hover {{ border-color: {BAD}; }}

QPushButton#seg {{ border-radius: 0px; padding: 6px 14px; margin: 0px; }}
QPushButton#seg:checked {{ background: #1b2a4a; border-color: {ACCENT}; color: white; font-weight: 700; }}
QPushButton#seg[pos="left"] {{ border-top-left-radius: 8px; border-bottom-left-radius: 8px; }}
QPushButton#seg[pos="right"] {{ border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}

QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px; }}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; selection-background-color: #1b2a4a; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {BORDER}; border-radius: 4px; background: {PANEL_ALT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QTabWidget::pane {{ border: none; }}
QTabBar {{ font-weight: 600; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 16px; border: none; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QTableWidget {{ background: {PANEL}; border: none; gridline-color: {BORDER}; alternate-background-color: #111726; selection-background-color: #1b2a4a; }}
QHeaderView::section {{ background: {PANEL_ALT}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER}; padding: 6px 8px; font-weight: 700; }}
QTextEdit, QPlainTextEdit {{ background: #0a0e16; border: none; font-family: {MONO}; font-size: 11px; }}

QProgressBar {{ background: {PANEL_ALT}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 24px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QSplitter::handle {{ background: transparent; }}
QStatusBar {{ background: transparent; color: {MUTED}; }}
QMessageBox, QDialog {{ background: {PANEL}; }}
"""
