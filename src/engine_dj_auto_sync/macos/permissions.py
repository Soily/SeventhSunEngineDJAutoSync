"""First-launch macOS consent for the installed AutoSync application."""
import ctypes
import subprocess


PREFERENCES = "x-apple.systempreferences:com.apple.preference.security?Privacy_"


def system_settings(section):
    subprocess.run(["/usr/bin/open", PREFERENCES + section], check=True, timeout=10)


def explain(title, description, section):
    from PySide6.QtWidgets import QMessageBox

    dialog = QMessageBox()
    dialog.setWindowTitle(title)
    dialog.setText(description)
    settings = dialog.addButton("Open System Settings", QMessageBox.ActionRole)
    retry = dialog.addButton("Check Again", QMessageBox.AcceptRole)
    dialog.addButton("Quit", QMessageBox.RejectRole)
    dialog.setDefaultButton(settings)
    while True:
        dialog.exec()
        if dialog.clickedButton() != settings:
            return dialog.clickedButton() == retry
        system_settings(section)


def authorize():
    """Request permissions from the installed app's interactive user session."""
    ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    for api in (ax.AXIsProcessTrusted, cg.CGPreflightScreenCaptureAccess,
                cg.CGRequestScreenCaptureAccess):
        api.argtypes = []
        api.restype = ctypes.c_bool

    while not ax.AXIsProcessTrusted():
        if not explain(
            "Allow Accessibility",
            "Enable Seventh Sun Engine DJ AutoSync in Accessibility so it can select tracks "
            "and playlists in Engine DJ. If it is missing, add the app from Applications. "
            "Return here and choose Check Again.",
            "Accessibility",
        ):
            return False

    if not cg.CGPreflightScreenCaptureAccess():
        cg.CGRequestScreenCaptureAccess()
    while not cg.CGPreflightScreenCaptureAccess():
        if not explain(
            "Allow Screen Recording",
            "Enable Seventh Sun Engine DJ AutoSync in Screen & System Audio Recording so it "
            "can read Engine DJ's visible playlists and menus. AutoSync captures screen images "
            "for local recognition. It does not record audio. If macOS asks you to quit and "
            "reopen AutoSync, do that from Applications.",
            "ScreenCapture",
        ):
            return False

    while True:
        try:
            result = subprocess.run(
                ["/usr/bin/osascript", "-e", 'tell application "System Events" to count processes'],
                capture_output=True, timeout=120,
            )
            if result.returncode == 0:
                return True
        except subprocess.TimeoutExpired:
            pass
        if not explain(
            "Allow Automation",
            "Allow Seventh Sun Engine DJ AutoSync to control System Events in Automation. "
            "AutoSync uses it to find the Engine DJ window and send keyboard shortcuts. "
            "Return here and choose Check Again.",
            "Automation",
        ):
            return False
