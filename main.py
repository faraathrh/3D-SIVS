# ================================================================================================
# FILE: main.py (ENTRY POINT)
# Run with:  python main.py
# What it does: starts the Qt application, applies the dark theme, opens the main window and
# keeps it running until the user closes it.
# Everything else is in gui.py (window), ui/ (widgets), core/ (logic), embedding/, extraction/,
# verification/.
# ================================================================================================
import sys

from PyQt5.QtWidgets import QApplication

from gui import MainWindow
from ui import theme


# Create the Qt application object, load the stylesheet from ui/theme.py, show MainWindow and
# start the event loop (app.exec_()). sys.exit() passes the window's exit code back to the
# shell.
def main():
    # 1. The Qt application object (one per program).
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.STYLESHEET)
    # 2. The main window (gui.py) builds the whole interface.
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


# Only start the app when this file is run directly, not when it is imported (for example by
# tests).
if __name__ == "__main__":
    main()
