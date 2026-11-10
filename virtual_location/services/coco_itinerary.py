"""僅讀取 Excel 資料值，不執行公式或連結。"""
from dataclasses import dataclass
from pathlib import Path
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from ..core.models import GeoPoint
COCO_ORIGIN = GeoPoint(24.19564, 120.70676)
COCO_ORIGIN_NAME = '臺中市北屯區敦富路725號'
@dataclass(frozen=True)
class CocoStop:
    number: int
    name: str
    address: str
    latitude: float
    longitude: float
    note: str = ''
    district: str = ''
    @property
    def point(self): return GeoPoint(self.latitude, self.longitude)
def load_itinerary(path: Path):
    ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(path) as z:
        strings=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            strings=[''.join(e.itertext()) for e in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si',ns)]
        book=ET.fromstring(z.read('xl/workbook.xml'))
        sheet=book.find('m:sheets/m:sheet',ns)
        rid=sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        rel=next(r for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')) if r.get('Id')==rid)
        target=rel.get('Target'); target=target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
        rows=[]
        for row in ET.fromstring(z.read(target)).findall('.//m:row',ns):
            cells={}
            for c in row:
                col=''.join(x for x in c.get('r','') if x.isalpha())
                v=c.find('m:v',ns); inline=c.find('m:is',ns)
                cells[col]=('' if c.find('m:f',ns) is not None else strings[int(v.text)] if c.get('t')=='s' else ''.join(inline.itertext()) if inline is not None else v.text if v is not None else '')
            if not str(cells.get('A','')).isdigit(): continue
            number=int(cells['A'])
            point=GeoPoint(float(cells['E']),float(cells['F']))
            if not cells.get('C'): raise ValueError(f'第 {number} 站缺少名稱')
            rows.append(CocoStop(number,cells['C'],cells.get('D',''),point.latitude,point.longitude,cells.get('H','')))
    rows.sort(key=lambda s:s.number)
    if not rows or [s.number for s in rows]!=list(range(1,len(rows)+1)): raise ValueError('分店序號必須從 1 開始且連續、不重複')
    return COCO_ORIGIN, rows


def load_taipei(path: Path):
    import json
    rows = [CocoStop(**row) for row in json.loads(path.read_text(encoding='utf-8'))]
    if [s.number for s in rows] != list(range(1, len(rows)+1)):
        raise ValueError('台北門市編號不連續')
    for stop in rows:
        stop.point  # 驗證座標範圍
    return rows
