"""Line protocol for the Windows native input/OCR adapter.

The native PowerShell worker keeps ownership of desktop actions. This process
runs only the same Python controller used by macOS, with no GUI input itself.
"""
import base64
import json
from pathlib import Path
import sys

# Also works in an uninstalled src checkout and the embedded installer runtime.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine_dj_auto_sync.navigation import Frame, Navigator, Row, StaleFrame, TreeModel, pillow_profile
from engine_dj_auto_sync.navigation_trace import record_if_requested


def receive():
    line = sys.stdin.readline()
    if not line:
        raise EOFError('Windows navigation adapter disconnected.')
    return json.loads(base64.b64decode(line).decode('utf-8'))


def send(message):
    print(json.dumps(message, ensure_ascii=True), flush=True)


def exchange(op, **payload):
    send(dict(op=op, **payload))
    reply=receive()
    if 'error' in reply:
        detail=reply['error']
        if detail.startswith(('Navigation frame changed','Navigation frame or sidebar geometry changed','Sidebar geometry changed')):
            raise StaleFrame(detail)
        raise ValueError(detail)
    return reply


class WindowsAdapter:
    def image_bytes(self,frame):
        return self.image_path.read_bytes()

    def observe(self):
        data=exchange('observe')
        region=tuple(data['region'])
        self.image_path=Path(data['image'])
        profile=pillow_profile(self.image_path,region[3])
        rows=tuple(sorted((Row(r['text'],r['x'],r['y'],tuple(r['point']),raw=r) for r in data['rows']),key=lambda r:r.y))
        return Frame(rows,profile,region,data['token'])

    def verify(self, frame):
        exchange('verify',token=frame.token,region=frame.region)

    def scroll(self,frame,direction,notches):
        exchange('scroll',token=frame.token,region=frame.region,direction=direction,notches=notches)

    def resize(self,frame,width):
        exchange('resize',token=frame.token,region=frame.region,width=width)

    def expand(self,frame,row):
        exchange('expand',token=frame.token,region=frame.region,point=row.point)

    def confirm(self,frame,row,name):
        reply=exchange('confirm',token=frame.token,region=frame.region,point=row.point,name=name)
        fresh=self.observe()
        hits=[r for r in fresh.rows if abs(r.y-row.y)<=4]
        return fresh,hits[0] if reply.get('matched') and len(hits)==1 else None


def main():
    try:
        path=receive()['navigation']
        report=lambda message:send(dict(op='log',message=message))
        adapter=record_if_requested(WindowsAdapter(),path,report)
        frame,row=Navigator(TreeModel(path),adapter,report).locate()
        send(dict(op='result',token=frame.token,point=row.point,x=row.x,y=row.y,text=row.text))
    except (ValueError,RuntimeError,OSError,EOFError,KeyError) as error:
        send(dict(op='failed',message=str(error)))
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
