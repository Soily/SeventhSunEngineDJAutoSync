import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from engine_dj_auto_sync.core.config import AppConfig
from engine_dj_auto_sync.windows_startup import choose_mode, engine_environment, prepare_engine
from engine_dj_auto_sync.windows_desktop import is_lock_screen_process


@pytest.mark.parametrize('bad', [[1920], [1920, 0], [True, 1080], '1920x1080', [1920.0, 1080]])
def test_invalid_resolution(tmp_path, bad):
    p = tmp_path / 'config.json'
    p.write_text(json.dumps({'display_resolution': bad}))
    with pytest.raises(ValueError, match='display_resolution'):
        AppConfig.load(p)


def test_config_defaults_and_opt_in(tmp_path):
    p = tmp_path / 'config.json'
    p.write_text('{}')
    cfg = AppConfig.load(p)
    assert cfg.display_resolution is None and cfg.engine_render_backend == 'default'
    p.write_text(json.dumps({'display_resolution': [1920, 1080], 'engine_render_backend': 'software'}))
    cfg = AppConfig.load(p)
    assert cfg.display_resolution == [1920, 1080] and cfg.engine_render_backend == 'software'
    cfg.save(p)
    assert AppConfig.load(p) == cfg


def test_invalid_backend(tmp_path):
    p = tmp_path / 'config.json'
    p.write_text('{"engine_render_backend":"unknown"}')
    with pytest.raises(ValueError, match='engine_render_backend'):
        AppConfig.load(p)


def mode(width, height, bits, hz):
    return SimpleNamespace(dmPelsWidth=width, dmPelsHeight=height, dmBitsPerPel=bits, dmDisplayFrequency=hz)


def test_mode_selection():
    best = mode(1920, 1080, 32, 60)
    assert choose_mode([mode(1024, 768, 32, 60), mode(1920, 1080, 16, 60), mode(1920, 1080, 32, 75), best], [1920, 1080]) is best
    assert choose_mode([best], [2560, 1440]) is None


def test_environment_isolation():
    base = {'PATH': 'example'}
    assert engine_environment('software', base)['QT_QUICK_BACKEND'] == 'software'
    assert engine_environment('default', base) == base
    assert 'QT_QUICK_BACKEND' not in base


def test_display_before_engine_launch(tmp_path):
    exe = tmp_path / 'Engine DJ.exe'; exe.touch()
    cfg = AppConfig(engine_executable=str(exe), display_resolution=[1920, 1080], engine_render_backend='software')
    calls = []
    with patch('engine_dj_auto_sync.windows_startup.set_resolution', side_effect=lambda r: calls.append('display')), \
         patch('engine_dj_auto_sync.windows_startup.engine_running', return_value=False), \
         patch('engine_dj_auto_sync.windows_startup.subprocess.Popen', side_effect=lambda *a, **k: calls.append(k['env']['QT_QUICK_BACKEND'])), \
         patch('engine_dj_auto_sync.windows_startup.maximize_engine_window', side_effect=lambda log: calls.append('maximize')):
        prepare_engine(cfg, Mock())
    assert calls == ['display', 'software', 'maximize']


def test_no_duplicate_engine(tmp_path):
    exe = tmp_path / 'Engine DJ.exe'; exe.touch()
    with patch('engine_dj_auto_sync.windows_startup.engine_running', return_value=True), \
         patch('engine_dj_auto_sync.windows_startup.subprocess.Popen') as launch, \
         patch('engine_dj_auto_sync.windows_startup.maximize_engine_window') as maximize:
        prepare_engine(AppConfig(engine_executable=str(exe)), Mock())
    launch.assert_not_called()
    maximize.assert_called_once()


def test_display_failure_does_not_prevent_engine_start(tmp_path):
    exe = tmp_path / 'Engine DJ.exe'; exe.touch()
    with patch('engine_dj_auto_sync.windows_startup.set_resolution', side_effect=OSError('unsupported')), \
         patch('engine_dj_auto_sync.windows_startup.engine_running', return_value=False), \
         patch('engine_dj_auto_sync.windows_startup.subprocess.Popen') as launch, \
         patch('engine_dj_auto_sync.windows_startup.maximize_engine_window'):
        log = Mock()
        prepare_engine(AppConfig(engine_executable=str(exe), display_resolution=[1920,1080]), log)
    launch.assert_called_once()
    log.warning.assert_called_once()


@pytest.mark.parametrize('path,expected', [(r'C:\Windows\SystemApps\LockApp.exe', True), ('LOGONUI.EXE', True), ('Engine DJ.exe', False), ('notlockapp.exe', False)])
def test_lock_screen_name(path, expected):
    assert is_lock_screen_process(path) is expected


def test_window_setup_failure_does_not_prevent_service(tmp_path):
    exe = tmp_path / 'Engine DJ.exe'; exe.touch()
    with patch('engine_dj_auto_sync.windows_startup.engine_running', return_value=True), \
         patch('engine_dj_auto_sync.windows_startup.maximize_engine_window', side_effect=OSError('not ready')):
        log = Mock()
        prepare_engine(AppConfig(engine_executable=str(exe)), log)
    log.warning.assert_called_once()


def test_maximization_helper_runs_without_console():
    from engine_dj_auto_sync.windows_startup import maximize_engine_window
    with patch('engine_dj_auto_sync.windows_startup.subprocess.run', return_value=SimpleNamespace(
            returncode=0, stdout=b'Engine DJ window verified', stderr=b'')) as run:
        maximize_engine_window(Mock())
    args, kwargs = run.call_args
    assert args[0][-1].endswith('MaximizeEngineWindow.ps1')
    assert kwargs['capture_output'] is True
    assert 'creationflags' in kwargs
