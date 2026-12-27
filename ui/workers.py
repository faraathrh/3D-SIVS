# ================================================================================================
# FILE: ui/workers.py
# PURPOSE: run slow jobs (embedding, scaling tests...) on a background thread so the window
# never freezes.
# ================================================================================================
"""Run slow work off the GUI thread so the window never freezes."""
from PyQt5.QtCore import QThread, pyqtSignal


# A Qt thread that runs ONE function. It reports back with two signals: 'succeeded' (with the
# result) or 'failed' (with the error text).
class Task(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    # Remember the function and its arguments; they are run later by start().
    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn, self._args, self._kwargs = fn, args, kwargs

    # Called by Qt in the new thread after start(). Errors are caught and sent to the
    # window, never swallowed.
    def run(self):
        try:
            self.succeeded.emit(self._fn(*self._args, **self._kwargs))
        except Exception as exc:  # surfaced to the UI, never swallowed
            self.failed.emit(str(exc) or exc.__class__.__name__)
