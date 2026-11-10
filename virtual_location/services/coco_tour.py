"""單一背景執行緒序列化所有裝置操作，快照供 Eel 輪詢。"""
import math, queue, threading, time
from dataclasses import asdict
from ..core.models import GeoPoint
from ..core.geo_math import destination_point, haversine_distance, initial_bearing
from .routing import plan_route
from .arrival_mail import DEFAULT_EMAIL, validate_email
class CocoTour:
    def __init__(self,origin,stops,notifier=None):
        self.origin=origin;self.stops=stops;self.notifier=notifier
        self.lock=threading.RLock();self.commands=queue.Queue();self.cancel=threading.Event();self.closed=threading.Event();self.device=None
        self.closing=False;self.pending_move=False;self.last_move=0
        self.state=dict(status='尚未連線',busy=False,connected=False,position=None,speed_kmh=19.,email=DEFAULT_EMAIL,visited=[],route=[],arrival=None,error='',target=None)
        self.thread=threading.Thread(target=self._run,daemon=True);self.thread.start()
    def snapshot(self):
        with self.lock:
            import copy
            result=copy.deepcopy(self.state)
        result['mail_status']=self.notifier.status if self.notifier else '未設定通知'
        return result
    def _update(self,**values):
        with self.lock: self.state.update(values)
    def _submit(self,kind,value=None):
        with self.lock:
            if self.closing: raise ValueError('正在結束')
            if self.state['busy'] or self.pending_move: raise ValueError('請等待目前操作完成，或先停下')
            if kind!='connect' and not self.state['connected']: raise ValueError('請先連線至出發點')
            if kind=='connect' and self.state['connected']: raise ValueError('已連線')
            self.cancel.clear();self.state.update(busy=True,error='',arrival=None)
            self.commands.put((kind,value))
    def connect(self,device,initial=None):
        point = self.origin if initial is None else initial
        # 在送入背景工作前驗證座標。
        point = GeoPoint(float(point.latitude), float(point.longitude))
        self._submit('connect',(device,point))
    def next_stop(self,number=None):
        if number is None: number=next((s.number for s in self.stops if s.number not in self.snapshot()['visited']),1)
        n=float(number)
        if not n.is_integer() or not 1<=n<=len(self.stops): raise ValueError('分店編號超出範圍')
        self._submit('route',int(n))
    def select_itinerary(self, origin, stops):
        with self.lock:
            if self.closing or self.state['busy'] or self.pending_move:
                raise ValueError('請先停下並等待操作完成，再切換縣市')
            self.origin = origin
            self.stops = stops
            self.state.update(visited=[],route=[],arrival=None,target=None,error='',status='已切換縣市；連線中的目前座標維持原位')

    def set_speed(self,value):
        speed=float(value)
        if not math.isfinite(speed) or not .1<=speed<=120: raise ValueError('速度範圍為 0.1～120 km/h')
        self._update(speed_kmh=speed)
    def set_email(self,value): self._update(email=validate_email(value))
    def pause(self): self.cancel.set()
    def move(self,direction):
        if direction not in ('up','right','down','left'): raise ValueError('無效方向')
        with self.lock:
            if self.closing or self.state['busy'] or not self.state['connected'] or self.pending_move: return
            if time.monotonic()-self.last_move<1: return
            self.last_move=time.monotonic();self.pending_move=True;self.commands.put(('move',direction))
    def close(self):
        with self.lock:
            if self.closing: return
            self.closing=True;self.cancel.set();self.commands.put(('close',None))
    def wait_closed(self,timeout=None): return self.closed.wait(timeout)
    def _point(self,p):
        self.device.set_location(p);self._update(position=asdict(p))
    def _run(self):
        try:
            while True:
                kind,value=self.commands.get()
                if kind=='close':
                    try:
                        if self.device and self.device.is_connected: self.device.reset_location()
                    except Exception as exc: self._update(error=f'恢復定位失敗：{exc}')
                    finally:
                        if self.device: self.device.disconnect()
                    self._update(connected=False,busy=False,status='已結束');return
                try:
                    if kind=='connect':
                        self._update(status='正在連線');self.device, initial=value;self.device.connect();self._point(initial)
                        self._update(connected=True,status='已連線，停留在出發點')
                    elif kind=='move':
                        if self.closing: continue
                        st=self.snapshot();p=GeoPoint(**st['position'])
                        self._point(destination_point(p,{'up':0,'right':90,'down':180,'left':270}[value],st['speed_kmh']/3.6))
                    elif kind=='route':
                        self._travel(self.stops[value-1])
                except Exception as exc:
                    self._update(error=str(exc),status='操作失敗，已停留')
                    if kind=='connect':
                        if self.device:
                            try: self.device.disconnect()
                            except Exception: pass
                        self._update(connected=False)
                finally:
                    with self.lock: self.pending_move=False;self.state['busy']=False
        finally: self.closed.set()
    def _travel(self,stop):
        self._update(status=f'規劃前往 {stop.number}：{stop.name}',target=stop.number)
        start=GeoPoint(**self.snapshot()['position'])
        route=plan_route(start,stop.point,profile='driving')
        route=[start]+route+[stop.point]
        if self.cancel.is_set(): self._update(status='已停下');return
        self._update(route=[asdict(p) for p in route],status=f'前往 {stop.name}')
        position=start; index=1
        while index<len(route):
            if self.cancel.is_set(): self._update(status='已停下');return
            distance=self.snapshot()['speed_kmh']/3.6
            while index<len(route):
                target=route[index]; remaining=haversine_distance(position,target)
                if remaining<=distance:
                    distance-=remaining;position=target;index+=1
                else:
                    position=destination_point(position,initial_bearing(position,target),distance);break
            self._point(position)
            if index<len(route) and self.cancel.wait(1): self._update(status='已停下');return
        with self.lock:
            visited=self.state['visited']
            if stop.number not in visited: visited.append(stop.number)
            self.state.update(status=f'已抵達 {stop.name}',arrival=asdict(stop))
        if self.notifier: self.notifier.notify(stop,self.snapshot()['email'],stop.number+1 if stop.number<len(self.stops) else None)
