import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class IdleWorker:
    """Náhrada pracovního procesu: jen si pamatuje poslední zadání."""

    def __init__(self):
        self.job = None
        self.result = None

    def submit(self, key, joined, separate):
        self.job = (key, joined, separate)

    def cancel(self):
        self.job = None

    def poll(self):
        if self.job is None or self.result is None:
            return None
        key, self.job = self.job[0], None
        return key, self.result

    def close(self):
        self.job = None


@pytest.fixture(scope="session")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def worker():
    return IdleWorker()


@pytest.fixture
def session(app, worker, tmp_path, monkeypatch):
    from sectioner.gui.session import Session
    monkeypatch.setenv("SECTIONER_CONFIG", str(tmp_path / "config"))
    s = Session(worker)
    yield s
    s.close()
