import React,{useEffect,useRef,useState} from 'react';
import L from 'leaflet';
import {LocateFixed,Maximize2} from 'lucide-react';

const moving = new Set(['En route to scene','En route to hospital']);
const valid = p=>Array.isArray(p) && p.length===2 && p.every(Number.isFinite);
const icon = (kind,label)=>L.divIcon({className:`public-track-pin ${kind}`,html:`<span>${label}</span>`,iconSize:[32,32],iconAnchor:[16,16]});
const coordinates = p=>p.join(',');

export function PublicTrackingMap({tracking,tiles}) {
  const element=useRef(null), map=useRef(null), ambulance=useRef(null), overlays=useRef(null), previous=useRef(null), followRef=useRef(false);
  const [follow,setFollow]=useState(false), [mode,setMode]=useState('loading'), [attempt,setAttempt]=useState(0);
  const position=tracking.ambulance_point, pickup=tracking.pickup_point, destination=tracking.hospital?.point;
  const route=tracking.route?.points ?? [];
  const stage=tracking.mission_stage;
  const fit=()=>{const points=[position,pickup,destination,...route].filter(valid);if(map.current && points.length)map.current.fitBounds(points,{padding:[40,40],maxZoom:16,animate:false});};
  useEffect(()=>{
    const view=L.map(element.current,{scrollWheelZoom:false}).setView(position,14);
    map.current=view;overlays.current=L.layerGroup().addTo(view);
    const observer=new ResizeObserver(()=>view.invalidateSize({pan:false}));observer.observe(element.current);
    return ()=>{observer.disconnect();view.remove();map.current=null;ambulance.current=null;previous.current=null;};
  },[]);
  useEffect(()=>{
    const view=map.current;let loaded=false;setMode('loading');
    const layer=L.tileLayer(tiles.url,{maxZoom:19,updateWhenIdle:true,keepBuffer:1,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'+(tiles.german?' · Tiles by <a href="https://openstreetmap.de/germanstyle/">OpenStreetMap DE</a>':'')})
      .on('tileload',()=>{loaded=true;setMode('street');}).on('load',()=>{if(!loaded)setMode('offline');}).addTo(view);
    const timeout=setTimeout(()=>{if(!loaded)setMode('offline');},8500);
    return ()=>{clearTimeout(timeout);layer.remove();};
  },[tiles,attempt]);
  useEffect(()=>{
    const layer=overlays.current;layer.clearLayers();
    if(route.length>1) L.polyline(route,{color:'#087b75',weight:5,opacity:.9,dashArray:tracking.route.source==='OSRM'?undefined:'7 6'}).addTo(layer);
    if(valid(pickup))L.marker(pickup,{icon:icon('pickup','!'),title:'Pickup location'}).bindTooltip('Pickup location').addTo(layer);
    if(valid(destination)){const label=document.createElement('span');label.textContent=tracking.hospital.name || 'Selected hospital';L.marker(destination,{icon:icon('hospital','H'),title:label.textContent}).bindTooltip(label).addTo(layer);}
  },[JSON.stringify(route),pickup?.join(','),destination?.join(','),tracking.hospital?.name,tracking.route?.source]);
  useEffect(()=>{fit();},[pickup?.join(','),destination?.join(',')]);
  useEffect(()=>{
    if(!valid(position))return;
    const view=map.current, old=previous.current;previous.current=tracking;
    if(!ambulance.current)ambulance.current=L.marker(position,{icon:icon('ambulance','✚'),title:'Simulated ambulance',zIndexOffset:500}).addTo(view);
    const marker=ambulance.current;
    const draw=point=>{marker.setLatLng(point);if(marker.getElement())marker.getElement().dataset.point=coordinates(point);if(followRef.current && !view.getBounds().pad(-.15).contains(point))view.panInside(point,{animate:false,padding:[40,40]});};
    // Animate only between actual authorized positions on the previous recorded leg.
    const prior=old?.route?.points ?? [];
    if(!old || !moving.has(old.mission_stage) || !moving.has(stage) || old.mission_stage!==stage || !valid(old.ambulance_point) || coordinates(old.ambulance_point)===coordinates(position) || !prior.length || matchMedia('(prefers-reduced-motion: reduce)').matches){draw(position);return;}
    const end=prior.findIndex((p,i)=>i>0 && valid(p) && valid(prior[i-1]) && Math.abs(view.distance(prior[i-1],position)+view.distance(position,p)-view.distance(prior[i-1],p))<0.5);
    if(end<0){draw(position);return;}
    const path=[old.ambulance_point,...prior.slice(1,end),position];
    const lengths=path.slice(1).map((p,i)=>view.distance(path[i],p)), total=lengths.reduce((a,b)=>a+b,0);
    if(!total){draw(position);return;}
    let frame;const start=performance.now();
    const animate=now=>{const progress=Math.min(1,(now-start)/1100);let d=total*progress,i=0;while(i<lengths.length-1&&d>=lengths[i])d-=lengths[i++];const f=lengths[i]?Math.min(1,d/lengths[i]):1;draw(path[i].map((v,j)=>v+(path[i+1][j]-v)*f));if(progress<1)frame=requestAnimationFrame(animate);};
    frame=requestAnimationFrame(animate);return ()=>cancelAnimationFrame(frame);
  },[position?.join(','),stage,tracking.updated_at]);
  return <div className="public-track-map-frame"><div className="public-track-map" ref={element} aria-label="Simulated ambulance tracking map" data-map-mode={mode}/><div className="public-track-map-controls"><button type="button" className="secondary" aria-pressed={follow} onClick={()=>{followRef.current=!follow;setFollow(!follow);if(!follow)map.current.panTo(ambulance.current.getLatLng());}}><LocateFixed size={16}/>Follow ambulance</button><button type="button" className="secondary" onClick={()=>{followRef.current=false;setFollow(false);fit();}}><Maximize2 size={16}/>Recenter map</button></div><p className="detail" role="status">{mode==='offline'?'Street tiles unavailable; recorded route and markers still shown.':mode==='loading'?'Loading street map…':'OpenStreetMap street map'} {mode==='offline'&&<button type="button" className="link-button" onClick={()=>setAttempt(n=>n+1)}>Retry street tiles</button>}</p><div className="public-track-legend"><span>✚ Simulated ambulance</span><span>! Pickup</span><span>H Hospital</span></div></div>;
}
