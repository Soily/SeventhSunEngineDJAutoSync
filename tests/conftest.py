import pytest


@pytest.fixture(autouse=True)
def isolate_drive_discovery(monkeypatch):
    """Synthetic Windows paths in tests must never open the user's real Engine libraries."""
    monkeypatch.setattr('engine_dj_auto_sync.core.config.local_database', lambda path: False)
