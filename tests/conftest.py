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


@pytest.fixture(autouse=True)
def czech():
    """Testy porovnávají zdrojové texty, program sám začíná anglicky."""
    from sectioner.i18n import set_language
    set_language("cs")
    yield
    set_language("cs")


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
    from sectioner.gui.settings import Settings
    monkeypatch.setenv("SECTIONER_CONFIG", str(tmp_path / "config"))
    Settings().set("language", "cs")
    s = Session(worker)
    yield s
    s.close()
