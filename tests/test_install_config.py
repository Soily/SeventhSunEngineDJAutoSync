import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location('setup_config', Path(__file__).resolve().parents[1] / 'scripts' / 'Initialize-LocalConfig.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_existing_config_untouched(tmp_path):
    config = tmp_path / 'config.json'
    original = b'{"startup_mode": "automatic"}\n'
    config.write_bytes(original)
    def fail(_):
        raise AssertionError('Existing config must not prompt')
    assert not setup.initialize(config, tmp_path, {}, fail)
    assert config.read_bytes() == original


def test_first_run_discovers_and_preserves_safe_defaults(tmp_path):
    exe = tmp_path / 'Engine DJ' / 'Engine DJ.exe'
    exe.parent.mkdir()
    exe.touch()
    db = tmp_path / 'Engine Library' / 'Database2' / 'm.db'
    db.parent.mkdir(parents=True)
    db.touch()
    config = tmp_path / 'config.json'
    answers = iter([r'D:\ExampleMusic', '', 'Target', '', ''])
    assert setup.initialize(config, tmp_path, {'ProgramFiles': str(tmp_path)}, lambda _: next(answers))
    data = json.loads(config.read_text())
    assert data['engine_executable'] == str(exe)
    assert data['engine_databases'] == [str(db)]
    assert data['music_folders'] == [r'D:\ExampleMusic']
    assert data['target_playlist'] == 'Target'
    assert data['startup_mode'] == 'performance'
    assert data['display_resolution'] is None
    assert data['engine_render_backend'] == 'default'


def test_first_run_manual_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, 'discover_executable', lambda _: '')
    config = tmp_path / 'config.json'
    answers = iter([r'\\example-server\share\Music', '', 'Target', r'D:\Example\m.db', r'E:\Example\m.db', '', ''])
    assert setup.initialize(config, tmp_path, {}, lambda _: next(answers))
    data = json.loads(config.read_text())
    assert data['engine_databases'] == [r'D:\Example\m.db', r'E:\Example\m.db']
    assert data['engine_executable'] == ''


def test_mac_application_discovery(tmp_path, monkeypatch):
    from engine_dj_auto_sync.core import setup
    import sys

    monkeypatch.setattr(sys, 'platform', 'darwin')
    monkeypatch.setattr(setup, 'MAC_APPLICATIONS', tmp_path / 'Applications')
    monkeypatch.setattr(setup.Path, 'home', lambda: tmp_path / 'user')
    system = setup.MAC_APPLICATIONS / 'Engine DJ.app'
    user = setup.Path.home() / 'Applications' / 'Engine DJ.app'
    system.mkdir(parents=True)
    assert setup.discover_executable({}) == ''
    for app in (user, system):
        (app / 'Contents' / 'MacOS').mkdir(parents=True)
        assert setup.discover_executable({}) == str(app)
        assert setup.application_exists(str(app))
