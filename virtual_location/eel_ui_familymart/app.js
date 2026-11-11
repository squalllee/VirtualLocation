const $=id=>document.getElementById(id);let map,marker,line,lastRoute='',arrivalSeen=null,latest={},stopCount=0,storeLayer,cityChanging=false;
async function call(name,...args){try{return await eel[name](...args)();}catch(e){$('error').textContent=String(e.message||e);return null;}}
$('scan').onclick=async()=>{const r=await call('scan_devices');if(!r)return;$('device').replaceChildren();for(const d of r.devices){const o=new Option(d.name,d.id);o.disabled=!d.ready;$('device').add(o);}$('scanStatus').textContent=r.message;};
$('connect').onclick=()=>{
 const lat=$('originLat'),lon=$('originLon');
 if(!lat.reportValidity()||!lon.reportValidity())return;
 call('connect_device',$('device').value,Number(lat.value),Number(lon.value));
};
function go(n){arrivalSeen=null;return call('next_stop',Number(n));}
$('next').onclick=()=>go($('number').value);$('number').onkeydown=e=>{if(e.key==='Enter')go($('number').value);};
$('pause').onclick=()=>call('pause_tour');$('speedApply').onclick=()=>call('set_speed',Number($('speed').value));$('emailApply').onclick=()=>call('set_email',$('email').value);
$('exit').onclick=()=>call('reset_and_exit');$('stay').onclick=()=>$('arrival').close();$('arrivalNext').onclick=()=>{$('arrival').close();go($('arrivalNumber').value);};
document.addEventListener('keydown',e=>{if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||$('arrival').open||latest.busy||!latest.connected)return;const d={ArrowUp:'up',ArrowRight:'right',ArrowDown:'down',ArrowLeft:'left'}[e.key];if(d){e.preventDefault();call('keyboard_move',d);}});
async function poll(){const s=await call('get_state');if(s){latest=s;$('status').textContent=s.status;$('error').textContent=s.error;$('mail').textContent=s.mail_status;$('progress').textContent=`已走訪 ${s.visited.length} / ${stopCount}`;$('next').disabled=s.busy||!s.connected;$('connect').disabled=s.busy||s.connected;$('scan').disabled=s.busy||s.connected;$('originLat').disabled=s.busy||s.connected;$('originLon').disabled=s.busy||s.connected;$('city').disabled=s.busy||cityChanging;
if(s.position){const p=[s.position.latitude,s.position.longitude];$('position').textContent=p.map(v=>v.toFixed(7)).join(', ');if(map){if(!marker)marker=L.circleMarker(p,{radius:9,color:'#d86b22'}).addTo(map);else marker.setLatLng(p);}}
const route=JSON.stringify(s.route);if(map&&route!==lastRoute&&s.route.length){lastRoute=route;if(line)line.remove();line=L.polyline(s.route.map(p=>[p.latitude,p.longitude]),{color:'#276f50'}).addTo(map);map.fitBounds(line.getBounds(),{padding:[30,30]});}
if(s.arrival&&!s.busy&&arrivalSeen!==s.arrival.number){arrivalSeen=s.arrival.number;$('arrivalTitle').textContent=`已抵達 ${s.arrival.number}：${s.arrival.name}`;$('arrivalNote').textContent=s.arrival.address+' '+s.arrival.note;$('arrivalNumber').value=s.arrival.number<stopCount?s.arrival.number+1:1;$('arrival').showModal();}}
setTimeout(poll,700);}
function renderItinerary(data){
stopCount=data.stops.length;arrivalSeen=null;lastRoute='';
$('heading').textContent=`${data.city} ${stopCount} 店走訪`;
$('originName').textContent='手動輸入出發座標 · 每站抵達後確認下一段';
// 首次載入提供預設值；切換縣市保留使用者輸入。
if(!$('originLat').value && !$('originLon').value){
 $('originLat').value=data.origin.latitude;$('originLon').value=data.origin.longitude;
}
$('city').replaceChildren(...data.cities.map(city=>new Option(city,city,false,city===data.city)));
$('number').max=stopCount;$('number').value=1;$('arrivalNumber').max=stopCount;
$('stores').replaceChildren();if($('arrival').open)$('arrival').close();
if(line){line.remove();line=null;}if(storeLayer)storeLayer.clearLayers();
for(const stop of data.stops){
 const li=document.createElement('li');li.textContent=`${stop.district?stop.district+' · ':''}${stop.name}｜${stop.address}${stop.note?' · '+stop.note:''}`;$('stores').append(li);
 if(map){
  const icon=L.divIcon({className:'number-marker',html:`<span>${stop.number}</span>`,iconSize:[32,32],iconAnchor:[16,16]});
  const tooltip=document.createElement('span');tooltip.textContent=`${stop.number} ${stop.name} · ${stop.note||''}`;
  L.marker([stop.latitude,stop.longitude],{icon,title:`${stop.number} ${stop.name}`}).addTo(storeLayer).bindTooltip(tooltip);
 }
}
if(map&&data.stops.length)map.fitBounds(L.latLngBounds(data.stops.map(s=>[s.latitude,s.longitude])),{padding:[30,30]});
}
$('city').onchange=async()=>{
 cityChanging=true;$('city').disabled=true;
 const data=await call('select_city',$('city').value);
 if(data)renderItinerary(data);else{const old=await call('get_itinerary');if(old)$('city').value=old.city;}
 cityChanging=false;
};
(async()=>{const data=await call('get_itinerary');if(!data)return;if(window.L){map=L.map('map').setView([data.origin.latitude,data.origin.longitude],12);L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'© OpenStreetMap contributors',maxZoom:19}).addTo(map);storeLayer=L.layerGroup().addTo(map);}
renderItinerary(data);if(data.demo)$('scanStatus').textContent='模擬模式：不操作真實裝置、不寄信';poll();})();
