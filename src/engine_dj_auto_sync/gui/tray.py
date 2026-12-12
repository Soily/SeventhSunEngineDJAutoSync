"""Windows tray: mode selection, status, configuration and graceful exit."""
import ctypes
import os
from pathlib import Path
import subprocess
from threading import Thread


def run_tray(service, config_path):
    import pystray
    from PIL import Image, ImageDraw

    def message(text):
        ctypes.windll.user32.MessageBoxW(None, str(text), 'Seventh Sun Engine DJ AutoSync', 0x40)

    def status(icon, item):
        s = service.runtime.status()
        counts = s.get('inventory', {})
        message(f"Requested mode: {service.runtime.mode()}\nState: {s.get('state', 'unknown')}\n"
                f"{s.get('detail','')}\nReady: {counts.get('ready','-')} | Pending: {counts.get('pending','-')}\n"
                f"Last update: {s.get('updated_utc','-')}\n\n"
                "Before performing, select Performance Mode or Paused and wait until no import is running.\n"
                "Controller playback is not automatically detected.")

    def choose(mode):
        def action(icon, item):
            try:
                service.set_mode(mode)
                icon.update_menu()
            except (OSError, ValueError) as error:
                message(f'Mode change failed: {error}')
        return action

    def checked(mode):
        return lambda item: service.runtime.mode() == mode

    def retry(icon, item):
        if service.runtime.mode() != 'automatic':
            message('Select Automatic Sync first.')
            return
        answer = ctypes.windll.user32.MessageBoxW(None,
            'Retry an unconfirmed delivery only after checking Engine DJ. The database is rechecked before delivery. Continue?',
            'Retry unconfirmed import', 0x34)
        if answer == 6:
            try:
                service.retry_unconfirmed()
            except ValueError as error:
                message(error)

    def edit_config(icon, item):
        os.startfile(str(config_path))

    def open_log(icon, item):
        os.startfile(str(Path('logs/engine_dj_auto_sync.log').resolve()))

    def exit_app(icon, item):
        service.stop()
        icon.title = 'AutoSync: stopping after current operation'
        # Worker stops the icon only after the current native call/verification returns.

    image = Image.new('RGBA', (64,64), (0,0,0,0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((4,4,60,60), fill='#242936', outline='#e6a84b', width=4)
    draw.arc((15,15,49,49), 20, 190, fill='#ffc567', width=5)
    draw.arc((15,15,49,49), 200, 370, fill='#ffc567', width=5)
    draw.polygon([(14,32),(25,26),(24,38)], fill='#ffc567')
    draw.polygon([(50,32),(39,38),(40,26)], fill='#ffc567')
    item = pystray.MenuItem
    icon = pystray.Icon('SeventhSunEngineDJAutoSync', image, 'Seventh Sun Engine DJ AutoSync', pystray.Menu(
        item('Show status', status, default=True),
        pystray.Menu.SEPARATOR,
        item('Automatic Sync', choose('automatic'), checked=checked('automatic'), radio=True),
        item('Performance Mode (scan only)', choose('performance'), checked=checked('performance'), radio=True),
        item('Paused (no scan or import)', choose('paused'), checked=checked('paused'), radio=True),
        pystray.Menu.SEPARATOR,
        item('Open config.json (restart to apply)', edit_config),
        item('Open log', open_log),
        item('Retry unconfirmed import...', retry),
        item('Exit safely', exit_app)))

    errors = []
    def refresh():
        try:
            icon.title = f"AutoSync: {service.runtime.mode()} / {service.runtime.status().get('state','starting')}"
            icon.update_menu()
        except Exception as error:
            service.log.debug('Tray refresh unavailable: %s', error)
    service.on_change = refresh

    def worker():
        try:
            # Optional, explicit configuration; do not start a second Engine DJ process.
            if service.config.engine_executable:
                try:
                    exe = Path(service.config.engine_executable)
                    if not exe.is_file():
                        raise OSError(f'Engine DJ executable not found: {exe}')
                    check = subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                        "if (Get-Process -Name 'Engine DJ' -ErrorAction SilentlyContinue | Where-Object SessionId -eq (Get-Process -Id $PID).SessionId) { exit 0 }; exit 1"],
                        creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=15)
                    if check.returncode == 1:
                        subprocess.Popen([str(exe)], cwd=str(exe.parent))
                    elif check.returncode != 0:
                        raise OSError('Could not inspect Engine DJ process.')
                except (OSError, subprocess.SubprocessError) as error:
                    service.log.warning('Optional Engine DJ startup failed: %s', error)
            service.run()
        except Exception as error:
            errors.append(error)
            service.log.exception('Continuous worker stopped: %s', error)
        finally:
            icon.stop()

    thread = Thread(target=worker, name='AutoSync', daemon=False)
    def setup(i):
        i.visible = True
        thread.start()
    try:
        icon.run(setup=setup)
    finally:
        service.stop()
        if thread.ident is not None:
            thread.join()

    return 1 if errors else 0
