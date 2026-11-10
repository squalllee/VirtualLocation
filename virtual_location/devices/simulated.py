"""不操作實體裝置的軟體模擬。"""
from ..core.factory import DeviceFactory
from ..core.interfaces import ILocationDevice
from ..core.models import DeviceType
@DeviceFactory.register(DeviceType.SIMULATED)
class SimulatedDevice(ILocationDevice):
    def __init__(self, info): self._info=info; self._connected=False; self.position=None
    @property
    def info(self): return self._info
    @property
    def is_connected(self): return self._connected
    def connect(self): self._connected=True
    def set_location(self, point):
        if not self._connected: raise RuntimeError('尚未連線')
        self.position=point
    def reset_location(self): self.position=None
    def disconnect(self): self._connected=False
