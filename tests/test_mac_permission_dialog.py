from unittest.mock import Mock

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel

from engine_dj_auto_sync.macos import permissions


def permission_window():
    return next(
        widget for widget in QApplication.topLevelWidgets()
        if widget.objectName() == "macosPermissionDialog"
        and widget.isVisible()
    )


def button(dialog, label):
    return next(button for button in dialog.findChild(QDialogButtonBox).buttons()
                if button.text() == label)


def test_existing_grants_skip_dialog():
    granted = Mock(return_value=True)
    screen, reopen = Mock(), Mock()
    steps = [(granted, "Accessibility", ""), (granted, "ScreenCapture", ""),
             (granted, "Automation", "")]
    assert permissions.permission_dialog(steps, screen, reopen)
    screen.assert_not_called()
    reopen.assert_not_called()


def test_open_settings_keeps_dialog_and_new_grants_advance_it(qtbot, monkeypatch):
    allowed = {"Accessibility": False, "ScreenCapture": False}
    reopen = Mock()
    steps = [
        (lambda: allowed["Accessibility"], "Accessibility", "Accessibility help"),
        (lambda: allowed["ScreenCapture"], "ScreenCapture", "Screen help"),
        (lambda: True, "Automation", "Automation help"),
    ]

    def open_settings(section):
        assert section == "Accessibility"
        allowed[section] = True

    def grant_screen():
        allowed["ScreenCapture"] = True

    def allow_accessibility():
        nonlocal dialog
        dialog = permission_window()
        QTimer.singleShot(2000, dialog, dialog.reject)
        button(dialog, "Open System Settings").click()
        assert dialog.isVisible()
        dialog.findChild(QTimer).timeout.emit()
        QTimer.singleShot(
            0, lambda: button(dialog, "Request Screen Access").click()
        )

    dialog = None
    monkeypatch.setattr(permissions, "system_settings", open_settings)
    QTimer.singleShot(0, allow_accessibility)
    assert permissions.permission_dialog(steps, grant_screen, reopen)
    assert all(allowed.values())
    reopen.assert_not_called()


def test_quit_and_reopen_starts_relaunch_and_ends_dialog(qtbot):
    reopen = Mock()

    def choose_restart():
        dialog = permission_window()
        QTimer.singleShot(2000, dialog, dialog.reject)
        button(dialog, "Quit && Reopen").click()

    QTimer.singleShot(0, choose_restart)
    assert not permissions.permission_dialog([(lambda: False, "Accessibility", "")], Mock(), reopen)
    reopen.assert_called_once_with()


def test_screen_prompt_is_not_requested_automatically(qtbot):
    request = Mock()
    reopen = Mock()

    def inspect_dialog():
        dialog = permission_window()
        assert dialog is not None
        request.assert_not_called()
        assert button(dialog, "Request Screen Access").isVisible()
        dialog.reject()

    QTimer.singleShot(0, inspect_dialog)

    assert not permissions.permission_dialog(
        [(lambda: False, "ScreenCapture", "Screen help")],
        request,
        reopen,
    )

    request.assert_not_called()
    reopen.assert_not_called()


def test_screen_permission_dialog_fits_all_controls(qtbot):
    request = Mock()
    reopen = Mock()

    message = (
        "Enable Seventh Sun Engine DJ AutoSync in Screen & System Audio "
        "Recording so it can read Engine DJ's visible playlists and menus. "
        "AutoSync captures screen images for local recognition and does "
        "not record audio. If AutoSync is missing from System Settings, "
        "choose Request Screen Access. If the switch is already on, "
        "choose Quit & Reopen."
    )

    def inspect_dialog():
        dialog = permission_window()

        try:
            assert not dialog.isModal()

            label = dialog.findChild(QLabel)
            assert label.height() >= label.heightForWidth(label.width())

            box = dialog.findChild(QDialogButtonBox)

            for control in box.buttons():
                if control.isVisible():
                    assert control.width() >= control.sizeHint().width()
                    assert control.height() >= control.sizeHint().height()

            assert button(dialog, "Request Screen Access").isVisible()
        finally:
            dialog.reject()

    QTimer.singleShot(0, inspect_dialog)

    assert not permissions.permission_dialog(
        [(lambda: False, "ScreenCapture", message)],
        request,
        reopen,
    )

    request.assert_not_called()
    reopen.assert_not_called()


def test_application_quit_exits_permission_setup(qtbot):
    request = Mock()
    reopen = Mock()

    def quit_application():
        dialog = permission_window()
        assert not dialog.isModal()

        QTimer.singleShot(2000, dialog, dialog.reject)
        QApplication.instance().quit()

    QTimer.singleShot(0, quit_application)

    assert not permissions.permission_dialog(
        [(lambda: False, "ScreenCapture", "Screen help")],
        request,
        reopen,
    )

    request.assert_not_called()
    reopen.assert_not_called()


def test_input_monitoring_permission_requested_only_on_click(qtbot):
    allowed = False
    def grant():
        nonlocal allowed
        allowed = True
    request = Mock(side_effect=grant)
    screen = Mock()
    reopen = Mock()

    def inspect_dialog():
        dialog = permission_window()
        request.assert_not_called()
        assert button(dialog, "Request Input Monitoring").isVisible()
        button(dialog, "Request Input Monitoring").click()

    QTimer.singleShot(0, inspect_dialog)
    assert permissions.permission_dialog(
        [(lambda: allowed, "ListenEvent", "Input Monitoring help")],
        screen, reopen, request_input=request)
    request.assert_called_once_with()
    screen.assert_not_called()
    reopen.assert_not_called()
