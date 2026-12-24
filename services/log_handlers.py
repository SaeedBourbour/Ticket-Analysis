"""File log handlers that survive Windows PermissionError (locked / ACL)."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler


class SafeRotatingFileHandler(RotatingFileHandler):
    """Never crash or spam stderr when Windows locks logs\\*.log.

    Important: do not call RotatingFileHandler.emit() — that method catches
    PermissionError itself and prints '--- Logging error ---' via handleError.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._disabled_due_to_lock = False

    def _open(self):
        try:
            return super()._open()
        except (PermissionError, OSError):
            self._disabled_due_to_lock = True
            raise

    def shouldRollover(self, record):  # noqa: N802
        if self._disabled_due_to_lock:
            return False
        try:
            return super().shouldRollover(record)
        except (PermissionError, OSError):
            self._disabled_due_to_lock = True
            return False

    def doRollover(self):  # noqa: N802
        if self._disabled_due_to_lock:
            return
        try:
            super().doRollover()
        except (PermissionError, OSError):
            self._disabled_due_to_lock = True

    def emit(self, record):  # noqa: N802
        if self._disabled_due_to_lock:
            return
        try:
            if self.shouldRollover(record):
                self.doRollover()
            # Use FileHandler.emit path without RotatingFileHandler.emit wrapper
            if self.stream is None:
                self.stream = self._open()
            logging.FileHandler.emit(self, record)
        except (PermissionError, OSError):
            self._disabled_due_to_lock = True
            try:
                if self.stream:
                    self.stream.close()
            except Exception:
                pass
            self.stream = None
            return
        except Exception:
            self.handleError(record)

    def handleError(self, record):  # noqa: N802
        exc = sys.exc_info()[1]
        if isinstance(exc, (PermissionError, OSError)):
            self._disabled_due_to_lock = True
            return
        # Keep default behaviour for unexpected errors, but never for locks.
        try:
            super().handleError(record)
        except Exception:
            return
