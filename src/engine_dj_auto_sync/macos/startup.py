"""Launch the configured macOS application through Launch Services."""
from pathlib import Path
import subprocess


def prepare_engine(config, log):
    if not config.engine_executable:
        return
    try:
        app = Path(config.engine_executable).expanduser().resolve()
        if app.suffix.lower() != '.app' or not (app / 'Contents' / 'MacOS').is_dir():
            raise OSError(f'Engine DJ application bundle not found: {app}')
        # Do not use -n: Launch Services reuses an existing instance. The
        # background flag avoids taking focus merely to start the application.
        subprocess.run(['/usr/bin/open', '-g', '-a', str(app)], check=True,
                       capture_output=True, text=True, timeout=30)
        log.info('Engine DJ macOS launch requested: %s', app)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        detail = getattr(error, 'stderr', None) or str(error)
        log.warning('Optional Engine DJ startup failed: %s', detail)
