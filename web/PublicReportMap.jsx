import React, {useEffect,useRef,useState} from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import {MapPin, Search} from 'lucide-react';
import {api} from './Auth';

const locationIcon = L.divIcon({className:'report-pin',iconSize:[28,36],iconAnchor:[14,33],
  html:'<span aria-hidden="true"></span>'});
const getPoint = ({lat,lng})=>[lat,lng];

export function PublicReportMap({graph, tiles, point, focus, devicePoint, onPin}) {
  const element = useRef(null);
  const map = useRef(null);
  const marker = useRef(null);
  const fallback = useRef(null);
  const selectPoint = useRef(onPin);
  selectPoint.current = onPin;
  const [mode,setMode] = useState('loading');
  const [attempt,setAttempt] = useState(0);

  useEffect(()=>{
    const view = L.map(element.current,{scrollWheelZoom:false,fadeAnimation:false}).setView(graph.center,graph.zoom ?? 14);
    map.current = view;
    fallback.current = L.layerGroup();
    view.on('click',event=>selectPoint.current(getPoint(event.latlng)));
    const resize = new ResizeObserver(()=>view.invalidateSize({pan:false}));
    resize.observe(element.current);
    return ()=>{resize.disconnect();view.remove();marker.current=null;};
  },[graph]);

  useEffect(()=>{
    setMode('loading');
    let loaded=0, errors=0;
    const layer = L.tileLayer(tiles.url,{maxZoom:19,updateWhenIdle:true,keepBuffer:1,
      attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'+
        (tiles.german?' · Tiles by <a href="https://openstreetmap.de/germanstyle/">OpenStreetMap DE</a>':'')
    }).on('loading',()=>{loaded=0;errors=0;})
      .on('tileload',()=>{loaded+=1;setMode('street');})
      .on('tileerror',()=>{errors+=1;})
      .on('load',()=>{if (!loaded && errors) setMode('offline');})
      .addTo(map.current);
    const timer = setTimeout(()=>{if (!loaded) setMode('offline');},8500);
    return ()=>{clearTimeout(timer);layer.remove();};
  },[graph,tiles,attempt]);

  useEffect(()=>{
    const layer = fallback.current;
    layer.clearLayers();
    if (mode!=='offline') {layer.remove();return;}
    graph.edges.forEach(([a,b])=>L.polyline([graph.nodes[a],graph.nodes[b]],{
      color:'#95aea9',weight:3,interactive:false}).addTo(layer));
    Object.entries(graph.sites).forEach(([label,node])=>L.circleMarker(graph.nodes[node],{
      radius:4,color:'#1c766b',interactive:false}).bindTooltip(label,{permanent:true,direction:'top'}).addTo(layer));
    layer.addTo(map.current);
  },[graph,mode]);

  useEffect(()=>{
    if (!point) {marker.current?.remove();marker.current=null;return;}
    const view = map.current;
    if (marker.current) marker.current.setLatLng(point);
    else marker.current = L.marker(point,{draggable:true,icon:locationIcon,title:'Selected incident pin',
      alt:'Selected incident pin',keyboard:true,autoPan:true})
      .on('dragend',event=>selectPoint.current(getPoint(event.target.getLatLng()))).addTo(view);
    if (focus) view.setView(focus,15,{animate:false});
    else if (view.getZoom()<12) view.setView(point,14);
    else if (!view.getBounds().pad(-.12).contains(point)) view.panTo(point);
  },[point,focus,graph]);

  useEffect(()=>{
    if (!devicePoint) return;
    if (!point && map.current.getZoom()<12) map.current.setView(devicePoint,14);
    const dot = L.circleMarker(devicePoint,{radius:7,color:'#fff',fillColor:'#2563eb',
      fillOpacity:1,weight:2,interactive:false}).addTo(map.current);
    return ()=>{dot.remove();};
  },[devicePoint,graph]);

  return <div className="report-map-frame">
    <div ref={element} className="report-map" aria-label="Incident location map" data-map-mode={mode}/>
    <div className="report-map-status" role="status">
      {mode==='street'?'Street map':mode==='offline'?(graph.edges.length?'Offline simulation map':'Street map unavailable · pins still work'):'Loading street map…'}
      {mode==='offline' && <button type="button" onClick={()=>setAttempt(n=>n+1)}>Retry street tiles</button>}
    </div>
  </div>;
}

export function PublicPlaceLookup({point, selected, configured, onSelect, onResolved}) {
  const [query,setQuery] = useState('');
  const [matches,setMatches] = useState([]);
  const [searchNote,setSearchNote] = useState('');
  const [busy,setBusy] = useState(false);
  const [resolved,setResolved] = useState(null);
  const lock = useRef(null);
  const currentSearch = useRef(null);
  useEffect(()=>()=>currentSearch.current?.abort(),[]);
  useEffect(()=>{currentSearch.current?.abort();currentSearch.current=null;lock.current=null;setQuery(selected?.label || "");setMatches([]);setBusy(false);setSearchNote("");setResolved(null);},[point,selected]);

  async function search() {
    if (busy || query.trim().length<2) return;
    const controller = new AbortController();
    currentSearch.current = controller;
    setBusy(true);setMatches([]);setSearchNote('');
    try {
      const outcome = await api('/public/map/search','POST',{query},AbortSignal.any([controller.signal,AbortSignal.timeout(16000)]));
      if (currentSearch.current!==controller || controller.signal.aborted) return;
      setMatches(outcome.results);
      if (outcome.results.length && outcome.warning && outcome.results.every(item=>item.source==='simulation'))
        setSearchNote('Address service unavailable. Choose an approximate simulation point and adjust the pin.');
      if (!outcome.results.length) setSearchNote(outcome.warning?
        'Address lookup is temporarily unavailable. You can still place a pin.' :
        'No matching place. Try a nearby public landmark or use the map.');
    } catch (err) {
      if (currentSearch.current===controller) setSearchNote(err.name==='TimeoutError'?'Address lookup timed out. Try again.':err.message);
    } finally {if (currentSearch.current===controller){currentSearch.current=null;setBusy(false);}}
  }

  async function reverse() {
    const current = point;
    lock.current = current;
    setResolved({point:current,text:'Looking up the selected pin…'});
    try {
      const result=await api('/public/map/reverse','POST',{latitude:current[0],longitude:current[1]},AbortSignal.timeout(12000));
      if (lock.current===current && result.label) onResolved?.({point:current,label:result.label,source:result.provider});
      if (lock.current===current) setResolved({point:current,text:result.label || 'No address found for this pin.',
        source:result.label?result.provider:null});
    } catch (err) {
      if (lock.current===current) setResolved({point:current,text:err.message});
    }
  }
  return <div className="report-place">
    <label className="field" htmlFor="report-place-query">Find an Indian city, village, address or landmark</label>
    <div className="place-form">
      <input id="report-place-query" value={query} maxLength={240} onChange={event=>{
          currentSearch.current?.abort();currentSearch.current=null;
          setBusy(false);setMatches([]);setSearchNote('');setQuery(event.target.value);
        }}
        onKeyDown={event=>{if(event.key==='Enter'){event.preventDefault();search();}}} placeholder="Landmark, street or area"/>
      <button type="button" className="secondary" disabled={busy || query.trim().length<2} onClick={search}>
        <Search size={15}/>{busy?'Searching…':'Search'}</button>
    </div>
    {searchNote && <p className="detail" role="status">{searchNote}</p>}
    {matches.length>0 && <ul className="place-results">
      {matches.map((item,i)=><li key={i}>
        <button type="button" className="link-button" onClick={()=>{onSelect(item);setMatches([]);setQuery(item.label);}}>{item.label}</button>
        <small className="detail">{item.source==="simulation"?"Approximate demo point · ":""}{item.point.map(n=>n.toFixed(5)).join(", ")}</small>
      </li>)}
    </ul>}
    {matches.some(place=>place.source==='OpenStreetMap') && <a className="detail" href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>}
    {configured && point && <button type="button" className="link-button report-reverse" onClick={reverse}><MapPin size={14}/>Look up pin address</button>}
    {resolved?.point===point && <div className="detail" role="status">{resolved.text}{resolved.source==='OpenStreetMap' &&
      <> · <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a></>}</div>}
  </div>;
}
