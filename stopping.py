"""Stopping a job that runs, at the person's request (the screen Jobs).

A job runs in a thread of its own, with a Token. Stopping it is safe because of one rule: from the moment it is asked to stop, no save of the job
is let through any more (commit() below, called for every save in datastore.py). A save that has begun is finished, also on the shared folder.
So a job ends either as if it had not run, or with the steps it had saved before.

How it ends soon: check() raises Stopped where rows are read or written and wherever a job says how far it is; and the databases of the job are
told to give up the question they are working on. Stopped is no Exception, so that nothing takes it for a fault of a file and goes on.
"""
import threading
import time
import weakref
from contextlib import contextmanager

_here = threading.local()
PAUSE = .001  # seconds a job steps aside for a screen, every 50 lines
_guests, _until, _door = 0, 0.0, threading.Lock()


class Stopped(BaseException):
    """The person stopped this job."""


class Token:
    def __init__(self):
        self.asked, self.saved, self.over, self.held = False, 0, False, 0
        self.lock, self.engines = threading.Lock(), weakref.WeakSet()

    def stop(self):
        """Ask the job to stop, and keep the databases from working on until it has."""
        with self.lock:
            if self.asked:
                return
            self.asked = True
        threading.Thread(target=self._press, name='stop', daemon=True).start()

    def _press(self):
        while not self.over:
            with self.lock:
                for engine in () if self.held else list(self.engines):
                    try:
                        engine.interrupt()
                    except Exception:  # closed meanwhile
                        pass
            time.sleep(.1)


@contextmanager
def under(token):
    """Within this, the thread belongs to the job of token."""
    _here.token = token
    try:
        yield
    finally:
        _here.token = None
        token.over = True


def asked():
    token = getattr(_here, 'token', None)
    return token is not None and token.asked


def check():
    if asked():
        raise Stopped()


@contextmanager
def guest():
    """Around an answer for the page: a job that reads lines meanwhile lets it go first (checked), for three seconds at most, as an answer
    can also wait for the person, who picks a file."""
    global _guests, _until
    with _door:
        _guests, _until = _guests + 1, time.monotonic() + 3
    try:
        yield
    finally:
        with _door:
            _guests -= 1


def checked(rows, every=2000):
    """rows, with a look now and then whether the job is to stop, and a turn for the other threads. An answer for the page is hundreds of
    short questions to a database, and after each it waits for Python to be free: without a turn that took seconds while a large file was
    read. Windows gives it only when the job sleeps, not when it merely offers it."""
    if getattr(_here, 'token', None) is None:
        yield from rows
        return
    for n, row in enumerate(rows):
        if not n % 50:
            time.sleep(PAUSE if _guests and time.monotonic() < _until else 0)
            if not n % every:
                check()
        yield row


def watch(engine):
    """A database connection (SQLite or DuckDB) that is told to give up when the job of this thread is stopped."""
    token = getattr(_here, 'token', None)
    if token is not None:
        with token.lock:
            token.engines.add(engine)
    return engine


@contextmanager
def commit():
    """Around a save: refused once the job is to stop, and never cut in half."""
    token = getattr(_here, 'token', None)
    if token is None:
        yield
        return
    with token.lock:
        if token.asked and not token.held:
            raise Stopped()
        token.held += 1
    try:
        yield
    finally:
        with token.lock:
            token.held -= 1


def saved():
    token = getattr(_here, 'token', None)
    if token is not None:
        token.saved += 1
