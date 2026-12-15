"""Exercise native probe output forwarding independently of the desktop."""
import importlib.util
import os
from pathlib import Path
import sys

import pytest

spec = importlib.util.spec_from_file_location('navigation_probe_script', Path(__file__).resolve().parents[1] / 'scripts' / 'navigation_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


@pytest.mark.parametrize('code', [0, 7])
def test_native_probe_records_both_streams_and_exit_code(tmp_path, capsys, code):
    command = [sys.executable, '-c',
               'import sys; print("Sidebar width before: 181 px", flush=True); '
               'print("Native diagnostic", file=sys.stderr, flush=True); '
               'print("Sidebar width after: 381 px", flush=True); '
               f'sys.exit({code})']
    assert probe.run_native_probe(command, os.environ.copy(), tmp_path) == code
    out = capsys.readouterr().out
    log, = tmp_path.glob('probe-*.log')
    for value in ('Sidebar width before: 181 px', 'Native diagnostic',
                  'Sidebar width after: 381 px', f'Native probe exit code: {code}'):
        assert value in out
        assert value in log.read_text(encoding='utf-8')


def test_failed_launch_leaves_diagnostic(tmp_path, capsys):
    with pytest.raises(OSError):
        probe.run_native_probe([str(tmp_path / 'nonexistent-program')], os.environ.copy(), tmp_path)
    log, = tmp_path.glob('probe-*.log')
    assert 'Native probe launch failed:' in log.read_text(encoding='utf-8')
    assert 'Native probe launch failed:' in capsys.readouterr().out
