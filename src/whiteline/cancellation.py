"""Cancellation for operations that own at most one child process at a time."""
from contextlib import contextmanager
import subprocess
from threading import Lock


class Cancelled(RuntimeError):
    """The user stopped the operation."""


class Cancellation:
    def __init__(self):
        self._lock = Lock()
        self._cancelled = False
        self._process = None

    @contextmanager
    def pending(self):
        """Serialize a short operation with cancellation."""
        with self._lock:
            if self._cancelled:
                raise Cancelled("Operation cancelled")
            yield

    def check(self):
        with self.pending():
            pass

    def cancel(self):
        with self._lock:
            self._cancelled = True
            if self._process is not None and self._process.poll() is None:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass

    def start(self, *args, **kwargs):
        with self.pending():
            if self._process is not None:
                raise RuntimeError("The previous child process has not been released")
            self._process = subprocess.Popen(*args, **kwargs)
            return self._process

    def release(self, process):
        with self._lock:
            if self._process is process:
                self._process = None
