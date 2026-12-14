"""Copy-only Qt file drag driven by macOS pointer events."""
import argparse
import ctypes as c
import os
from pathlib import Path
import threading
import time

from PySide6.QtCore import QMimeData, Qt, QTimer, QUrl
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QApplication, QLabel

from .vision import check_target


class Point(c.Structure):
    _fields_ = [('x', c.c_double), ('y', c.c_double)]


def drive(start, end, pid, started):
    api = c.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')

    def native(name, result, *args):
        fn = getattr(api, name)
        fn.restype, fn.argtypes = result, args
        return fn

    ptr, integer = c.c_void_p, c.c_int
    release = native('CFRelease', None, ptr)
    system = native('AXUIElementCreateSystemWide', ptr)()
    hit = native('AXUIElementCopyElementAtPosition', integer, ptr, c.c_float, c.c_float, c.POINTER(ptr))
    get_pid = native('AXUIElementGetPid', integer, ptr, c.POINTER(integer))
    create = native('CGEventCreateMouseEvent', ptr, ptr, integer, Point, integer)
    post = native('CGEventPost', None, integer, ptr)

    def verify(point, expected):
        element, owner = ptr(), integer()
        if hit(system, *point, c.byref(element)) or not element:
            raise RuntimeError('No accessible window at drag point.')
        try:
            if get_pid(element, c.byref(owner)) or owner.value != expected:
                raise RuntimeError('Drag source or destination is obscured.')
        finally:
            release(element)

    def send(kind, point):
        event = create(None, kind, Point(*point), 0)
        if not event:
            raise RuntimeError('Could not create pointer event.')
        post(0, event)
        release(event)

    try:
        verify(end, pid)
        verify(start, os.getpid())
        send(5, start)  # moved
        time.sleep(.1)
        send(1, start)  # left down
        finish = start
        try:
            time.sleep(.12)
            send(6, (start[0]-15, start[1]))
            if not started.wait(1):
                raise RuntimeError('Qt did not start a drag.')
            time.sleep(.25)
            for i in range(1, 21):
                send(6, tuple(a + (b-a)*i/20 for a, b in zip(start, end)))
                time.sleep(.025)
            time.sleep(.25)
            verify(end, pid)
            finish = end
        finally:
            if finish == start:
                send(6, start)
                time.sleep(.1)
            send(2, finish)  # left up
    finally:
        release(system)


def drag(folder, pid, point):
    app = QApplication([])
    started = threading.Event()
    errors = []
    results = []

    class Source(QLabel):
        def mouseMoveEvent(self, event):
            if started.is_set() or not event.buttons() & Qt.MouseButton.LeftButton:
                return
            transfer = QDrag(self)
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(folder))])
            transfer.setMimeData(mime)
            started.set()
            result = transfer.exec(Qt.DropAction.CopyAction)
            results.append(result)
            print('Qt drag result:', result, flush=True)

    def worker():
        try:
            drive(start, point, pid, started)
        except Exception as exc:
            errors.append(exc)

    widget = Source('AutoSync • ' + folder.name)
    widget.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
    widget.setGeometry(point[0]+180, point[1]-25, 180, 50)
    widget.show()
    widget.raise_()
    widget.activateWindow()
    start = widget.geometry().center().toTuple()
    thread = threading.Thread(target=worker)
    timer = QTimer()
    def finish_when_complete():
        if thread.is_alive():
            return
        if errors or not started.is_set() or results:
            timer.stop()
            app.quit()

    timer.timeout.connect(finish_when_complete)

    def begin():
        thread.start()
        timer.start(100)

    QTimer.singleShot(500, begin)
    app.exec()
    if errors:
        raise errors[0]
    if not started.is_set() or not results:
        raise RuntimeError('Drag interrupted before completion.')
    return results[0]


def main(argv=None):
    parser = argparse.ArgumentParser(prog='AutoSync drag worker')
    parser.add_argument('source', type=Path)
    parser.add_argument('pid', type=int)
    parser.add_argument('point', type=int, nargs=2)
    parser.add_argument('region', type=int, nargs=4)
    parser.add_argument('digest')
    args = parser.parse_args(argv)
    try:
        check_target(args.pid, tuple(args.region), args.digest)
    except ValueError as exc:
        print(exc, flush=True)
        return 10
    result = drag(args.source, args.pid, tuple(args.point))
    if result == Qt.DropAction.CopyAction:
        return 0

    print('Engine DJ did not accept the copy operation.', flush=True)
    return 11


if __name__ == '__main__':
    raise SystemExit(main())
