"""First-launch macOS consent for the installed AutoSync application."""
import ctypes
import subprocess


PREFERENCES = "x-apple.systempreferences:com.apple.preference.security?Privacy_"


def system_settings(section):
    subprocess.run(["/usr/bin/open", PREFERENCES + section], check=True, timeout=10)


def automation_allowed():
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", 'tell application "System Events" to count processes'],
            capture_output=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def authorize(reopen):
    """Request permissions from the installed app's interactive user session."""
    ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    for api in (ax.AXIsProcessTrusted, cg.CGPreflightScreenCaptureAccess,
                cg.CGRequestScreenCaptureAccess):
        api.argtypes = []
        api.restype = ctypes.c_bool

    steps = (
        (ax.AXIsProcessTrusted, "Accessibility",
            "Enable Seventh Sun Engine DJ AutoSync in Accessibility (Device Control and Data "
            "Access on some macOS versions). If it is missing, add the app from Applications. "
            "If the switch is already on and this step stays open, choose Quit & Reopen."),
        (cg.CGPreflightScreenCaptureAccess, "ScreenCapture",
            "Enable Seventh Sun Engine DJ AutoSync in Screen & System Audio Recording so it "
            "can read Engine DJ's visible playlists and menus. AutoSync captures screen images "
            "for local recognition and does not record audio. "
            "If AutoSync is missing from System Settings, choose Request Screen Access. "
            "If the switch is on and this step stays open, "
            "choose Quit & Reopen."),
        (automation_allowed, "Automation",
            "Allow Seventh Sun Engine DJ AutoSync to control System Events in Automation. "
            "AutoSync uses it to find the Engine DJ window and send keyboard shortcuts. "
            "Return here and choose Check Again."),
    )
    return permission_dialog(steps, cg.CGRequestScreenCaptureAccess, reopen)


def permission_dialog(steps, request_screen, reopen):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

    step = 0
    while step < len(steps) and steps[step][0]():
        step += 1
    if step == len(steps):
        return True

    dialog = QDialog()
    dialog.setObjectName("macosPermissionDialog")
    dialog.setModal(False)
    dialog.setWindowTitle("Seventh Sun Engine DJ AutoSync — macOS permissions")
    layout = QVBoxLayout(dialog)
    description = QLabel()
    description.setWordWrap(True)
    layout.addWidget(description)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
    settings = buttons.addButton("Open System Settings", QDialogButtonBox.ActionRole)
    request = buttons.addButton("Request Screen Access", QDialogButtonBox.ActionRole)
    retry = buttons.addButton("Check Again", QDialogButtonBox.ActionRole)
    restart = buttons.addButton("Quit && Reopen", QDialogButtonBox.ActionRole)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.setMinimumWidth(720)

    for button in buttons.buttons():
        button.setMinimumSize(button.sizeHint())

    def resize_dialog():
        margins = layout.contentsMargins()
        horizontal = margins.left() + margins.right()

        minimum_width = max(
            720,
            buttons.sizeHint().width() + horizontal + 24,
        )

        dialog.setMinimumWidth(minimum_width)
        width = max(minimum_width, dialog.width())

        text_width = width - horizontal
        description.setMinimumHeight(
            max(
                description.sizeHint().height(),
                description.heightForWidth(text_width),
            )
        )

        layout.invalidate()
        layout.activate()

        dialog.resize(
            width,
            max(
                layout.minimumSize().height(),
                layout.sizeHint().height(),
            ),
        )

    settings.setDefault(True)
    shown = None
    startup_error = None

    def show_step():
        nonlocal shown
        granted, section, message = steps[step]
        if section == shown:
            return
        shown = section
        description.setText(message)
        request.setVisible(section == "ScreenCapture")
        request.setEnabled(section == "ScreenCapture")
        resize_dialog()

    def advance():
        nonlocal step
        while step < len(steps) and steps[step][0]():
            step += 1
        if step == len(steps):
            dialog.accept()
        else:
            show_step()

    def open_settings():
        nonlocal startup_error
        try:
            system_settings(steps[step][1])
        except (OSError, subprocess.SubprocessError) as error:
            startup_error = error
            dialog.reject()

    def request_screen_once():
        nonlocal startup_error

        if step >= len(steps) or steps[step][1] != "ScreenCapture":
            return

        request.setEnabled(False)
        timer.stop()

        try:
            if not steps[step][0]():
                request_screen()
            if dialog.isVisible():
                advance()
        except (OSError, RuntimeError) as error:
            startup_error = error
            dialog.reject()
        finally:
            if dialog.isVisible():
                timer.start(800)

    def restart_app():
        nonlocal startup_error
        try:
            reopen()
        except (OSError, RuntimeError) as error:
            startup_error = error
        dialog.reject()

    def poll():
        if step < len(steps) and steps[step][1] != "Automation":
            advance()

    settings.clicked.connect(open_settings)
    request.clicked.connect(request_screen_once)
    retry.clicked.connect(advance)
    restart.clicked.connect(restart_app)
    timer = QTimer(dialog)
    timer.timeout.connect(poll)
    show_step()
    timer.start(800)
    app = QApplication.instance()

    def finish(_result):
        app.exit(0)

    dialog.finished.connect(finish)
    dialog.show()

    try:
        app.exec()
    finally:
        timer.stop()
        dialog.finished.disconnect(finish)
        dialog.hide()
    if startup_error is not None:
        raise startup_error
    return dialog.result() == QDialog.DialogCode.Accepted and step == len(steps)
