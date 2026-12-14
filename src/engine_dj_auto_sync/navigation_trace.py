"""Opt-in, local recording and deterministic replay of a navigation session.

Record the actual sidebar image and observations used by the controller. No
track audio or database writes. Replays never invoke a platform input API.
"""
import base64
import json
import os
from pathlib import Path
import uuid

from .navigation import Frame, Navigator, Row, StaleFrame, TreeModel


def row_data(row):
    return dict(text=row.text,x=row.x,y=row.y,point=list(row.point),confidence=row.confidence)


def restore_frame(data):
    raw=base64.b64decode(data['profile'])
    width=data['profile_width']
    profile=tuple(raw[i:i+width] for i in range(0,len(raw),width))
    rows=tuple(Row(r['text'],r['x'],r['y'],tuple(r['point']),r['confidence']) for r in data['rows'])
    return Frame(rows,profile,tuple(data['region']),data['token'])


class RecordingAdapter:
    def __init__(self, adapter, path, directory):
        self.adapter=adapter
        self.directory=Path(directory)/uuid.uuid4().hex
        self.directory.mkdir(parents=True)
        (self.directory/'navigation.json').write_text(json.dumps(path,ensure_ascii=False,indent=2),encoding='utf-8')
        self.sequence=0

    def _record(self,op,request,result=None,error=None):
        with (self.directory/'events.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(dict(op=op,request=request,result=result,error=error),ensure_ascii=False)+'\n')

    def _frame(self,frame):
        self.sequence+=1
        image=f'{self.sequence:05d}.png'
        if hasattr(self.adapter,'image_bytes'):
            (self.directory/image).write_bytes(self.adapter.image_bytes(frame))
        else:
            image=None
        return dict(image=image,region=list(frame.region),token=frame.token,
                    rows=[row_data(r) for r in frame.rows],profile_width=len(frame.profile[0]),
                    profile=base64.b64encode(b''.join(frame.profile)).decode('ascii'))

    def _call(self,op,request,call,encode=lambda result:None):
        try:
            result=call()
            encoded=encode(result)
        except Exception as error:
            self._record(op,request,error=dict(type=type(error).__name__,message=str(error)))
            raise
        self._record(op,request,encoded)
        return result

    def observe(self):
        return self._call('observe',{},self.adapter.observe,self._frame)

    def verify(self,frame):
        return self._call('verify',{},lambda:self.adapter.verify(frame))

    def scroll(self,frame,direction,notches):
        return self._call('scroll',dict(direction=direction,notches=notches),lambda:self.adapter.scroll(frame,direction,notches))

    @property
    def can_resize(self):
        return callable(getattr(self.adapter,"resize",None)) and getattr(self.adapter,"can_resize",True)

    def resize(self,frame,width):
        return self._call("resize",dict(width=width),lambda:self.adapter.resize(frame,width))

    def expand(self,frame,row):
        return self._call('expand',row_data(row),lambda:self.adapter.expand(frame,row))

    def confirm(self,frame,row,name):
        if not hasattr(self.adapter,'confirm'):
            return self._call('confirm',dict(row=row_data(row),name=name),lambda:(frame,None),
                              lambda result:dict(frame=self._frame(result[0]),hit=None))
        return self._call('confirm',dict(row=row_data(row),name=name),lambda:self.adapter.confirm(frame,row,name),
                          lambda result:dict(frame=self._frame(result[0]),hit=row_data(result[1]) if result[1] else None))


def record_if_requested(adapter, path, report):
    directory=os.environ.get('AUTOSYNC_NAV_TRACE_DIR')
    if not directory:
        return adapter
    recording=RecordingAdapter(adapter,path,directory)
    report(f'Local navigation recording: {recording.directory}')
    return recording


class ReplayAdapter:
    def __init__(self, directory):
        events=[json.loads(line) for line in (Path(directory)/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        self.can_resize=any(event["op"]=="resize" for event in events)
        self.events=iter(events)

    def next(self,op,request):
        event=next(self.events,None)
        if event is None or event['op']!=op or event['request']!=request:
            raise AssertionError(f'Navigation replay diverged: expected {event}, requested {op} {request}.')
        if event['error']:
            error=event['error']
            cls=StaleFrame if error['type']=='StaleFrame' else ValueError
            raise cls(error['message'])
        return event['result']

    def observe(self): return restore_frame(self.next('observe',{}))
    def verify(self,frame): self.next('verify',{})
    def scroll(self,frame,direction,notches): self.next('scroll',dict(direction=direction,notches=notches))
    def resize(self,frame,width): self.next("resize",dict(width=width))
    def expand(self,frame,row): self.next('expand',row_data(row))
    def confirm(self,frame,row,name):
        data=self.next('confirm',dict(row=row_data(row),name=name))
        fresh=restore_frame(data['frame'])
        hit=next((r for r in fresh.rows if row_data(r)==data['hit']),None)
        return fresh,hit


def replay(directory, report=print):
    directory=Path(directory)
    path=json.loads((directory/'navigation.json').read_text(encoding='utf-8'))
    adapter=ReplayAdapter(directory)
    result=Navigator(TreeModel(path),adapter,report).locate()
    if next(adapter.events,None) is not None:
        raise AssertionError('Recorded navigation actions remain after replay.')
    return result
