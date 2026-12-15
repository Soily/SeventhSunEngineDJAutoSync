"""Jenkins wrapper around the existing native installer tasks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[2]


def version():
    v = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:[a-zA-Z0-9.+-]*)', v):
        raise ValueError(f'Unsupported version for artifact name: {v!r}')
    if not (ROOT / 'ReleaseNotes' / f'v{v}.md').is_file():
        raise ValueError(f'Missing ReleaseNotes/v{v}.md')
    return v


def names(mode):
    v = version()
    suffix = '' if mode == 'Release' else '-test'
    return [f'SeventhSunEngineDJAutoSync-{v}-Windows-x64-Setup.exe',
            f'SeventhSunEngineDJAutoSync-{v}-macOS-arm64{suffix}.pkg']


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_artifact(path, create_checksum=False):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f'Missing or empty installer: {path}')
    with path.open('rb') as stream:
        expected = b'MZ' if path.suffix == '.exe' else b'xar!'
        if stream.read(len(expected)) != expected:
            raise ValueError(f'Unexpected installer file format: {path}')
    actual = digest(path)
    checksum = path.with_suffix(path.suffix + '.sha256')
    if create_checksum:
        checksum.write_text(f'{actual}  {path.name}\n', encoding='ascii')
    else:
        if checksum.read_text(encoding='ascii').strip() != f'{actual}  {path.name}':
            raise ValueError(f'Checksum mismatch: {path}')
    return actual


def run(*args, env=None):
    print('+', ' '.join(map(str, args)), flush=True)
    subprocess.run([str(a) for a in args], cwd=ROOT, env=env, check=True)


def build(os_name, mode):
    if os_name == 'windows' and (sys.platform != 'win32' or platform.machine().lower() not in ('amd64', 'x86_64')):
        raise ValueError('Windows x64 agent required')
    if os_name == 'macos' and (sys.platform != 'darwin' or platform.machine() != 'arm64'):
        raise ValueError('Native Apple Silicon Python required')
    # Keep the signing password out of dependency installation and test subprocesses.
    signing_password = os.environ.pop('KEYCHAIN_PASSWORD', None)
    expected = names(mode)[0 if os_name == 'windows' else 1]
    path = ROOT / 'dist' / expected
    # Never accept a stale artifact from an earlier build.
    path.unlink(missing_ok=True)
    path.with_suffix(path.suffix + '.sha256').unlink(missing_ok=True)
    run(sys.executable, '-m', 'venv', '.venv')
    python = ROOT / '.venv' / ('Scripts/python.exe' if os_name == 'windows' else 'bin/python')
    run(python, '-m', 'pip', 'install', '-e', '.[dev]')
    results = ROOT / 'ci-results'
    results.mkdir(exist_ok=True)
    test_env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    # The browser test is order-sensitive on both platforms. Run it in its own
    # process, without weakening its assertions or skipping coverage.
    run(python, '-m', 'pytest', 'tests', '-q', '-k', 'not test_browser_and_report',
        '--junitxml=ci-results/suite.xml', env=test_env)
    run(python, '-m', 'pytest', 'tests/test_monitoring.py::test_browser_and_report', '-q',
        '--junitxml=ci-results/browser.xml', env=test_env)
    if os_name == 'macos' and mode == 'Release':
        signing_env = dict(os.environ)
        if signing_password is not None:
            signing_env['KEYCHAIN_PASSWORD'] = signing_password
        run(python, 'scripts/build_release_installer.py', env=signing_env)
    else:
        run(python, 'scripts/autosync_tasks.py', 'package')
    check_artifact(path, create_checksum=os_name == 'windows')


def verify(mode, commit):
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Expected full source commit SHA')
    artifacts = {}
    for name in names(mode):
        path = ROOT / 'dist' / name
        artifacts[name] = check_artifact(path)
        checksum = path.with_suffix(path.suffix + '.sha256')
        artifacts[checksum.name] = digest(checksum)
    record = dict(version=version(), commit=commit, mode=mode, artifacts=artifacts)
    (ROOT / 'ci-release.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(record, indent=2))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command', required=True)
    subs.add_parser('version')
    p = subs.add_parser('build')
    p.add_argument('os_name', choices=['windows', 'macos'])
    p.add_argument('mode', choices=['Development', 'Release'])
    p = subs.add_parser('verify')
    p.add_argument('mode', choices=['Development', 'Release'])
    p.add_argument('commit')
    args = parser.parse_args()
    if args.command == 'version':
        print(version())
    elif args.command == 'build':
        build(args.os_name, args.mode)
    else:
        verify(args.mode, args.commit)


if __name__ == '__main__':
    main()
