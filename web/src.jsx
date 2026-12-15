import {StaffIdentityPanel} from './StaffIdentity';
import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import {
  Activity, Ambulance, ArrowRight, Building2, Clock3, Cross, History,
  LayoutDashboard, MapPin, Navigation, Plus, Radio, Route, Siren, X, Layers, LogOut, RefreshCw, Bell, ChartNoAxesColumn, UserRound, LifeBuoy, ClipboardList, Volume2, VolumeX
} from 'lucide-react';
import {api, Brand, Session} from './Auth';
import {Inventory, Notifications, Profile, Reports} from './Operations';
import {AdminPermissions} from './Admin';
import {Assistant, HelpCenter} from './Help';
import {PlaceSearch} from './PlaceSearch';
import {MissionRecords, PatternSummary, SeverityFields} from './IncidentRecords';
import {GeographicCredit, HospitalDetails, HospitalDirectory, mappedServiceComparison} from './HospitalDirectory';
import {PublicPortal, reportCategory} from './PublicPortal';
import {PublicQueue} from './PublicQueue';
import {DestinationChange, DestinationHistory} from './DestinationChanges';
import './style.css';
import './WorkspaceTheme.css';

const initial = {description:'',severity_override:null,point:null,temporary_fleet:false,pin_node:null,patient_name:'',patient_contact:'',notes:'',location:'', category:'Medical emergency', traffic:'Clear', alert:null,
  breathing_issue:null, bleeding:null, mobility:null, observations_reviewed:false};
const observationKeys=['alert','breathing_issue','bleeding','mobility'];
const observationsFrom=source=>Object.fromEntries(observationKeys.map(key=>[key,typeof source?.[key]==='boolean'?source[key]:null]));
const observationsKnown=source=>observationKeys.every(key=>typeof source?.[key]==='boolean');
const severityClass=value=>typeof value==='string'?value.toLowerCase():'';
const trafficLevels = ['Clear', 'Moderate', 'Heavy', 'Road closure'];
const isActive = mission => !['Completed','Cancelled'].includes(mission.status);

const targetHasStreet = (hospital,mission)=>(mission?.hospital ?? hospital)?.leg?.source === 'OSRM';
function RoadMap({devicePoint, data, mission, unit, hospital, scene, scenePoint, place, choosingPin, onPin, realHospitals=[], preview, onHospitalSelect, archivedRoute}) {
  const el = useRef(null);
  const map = useRef(null);
  const overlay = useRef(null);
  const ambulanceMarker = useRef(null);
  const previousMission = useRef(null);
  const [follow,setFollow] = useState(true);
  const followRef = useRef(true);
  followRef.current = follow;
  const [osm,setOsm] = useState(true);
  const [tileStatus,setTileStatus] = useState('loading');
  const pinAction = useRef(null);
  pinAction.current = choosingPin ? onPin : null;
  const initialCenter = useRef(place?.point ?? data.center);
  const tileError = tileStatus==='failed';
  useEffect(() => {
    map.current = L.map(el.current,{zoomControl:true, minZoom:5, fadeAnimation:false,zoomAnimation:false,markerZoomAnimation:false}).setView(initialCenter.current,place ? 15 : data.zoom ?? 13);
    overlay.current = L.layerGroup().addTo(map.current);
    map.current.on('click', event=>pinAction.current?.(event.latlng));
    const recordCenter = ()=>{
      const center = map.current.getCenter();
      if(el.current) el.current.dataset.center = [center.lat,center.lng].join(',');
    };
    map.current.on('moveend',recordCenter);
    map.current.on('dragstart',()=>setFollow(false));
    recordCenter();
    const view=map.current;
    let disposed=false;
    const sizing = new ResizeObserver(()=>{if(!disposed && map.current===view)view.invalidateSize({pan:false});});
    sizing.observe(el.current);
    return () => {disposed=true;sizing.disconnect();view.off("moveend",recordCenter);view.stop();view.remove();map.current=null;ambulanceMarker.current=null;};
  },[]);
  useEffect(() => {
    if (!osm) return;
    setTileStatus('loading');
    let loaded = 0;
    let failed = 0;
    let timeout;
    const base = data.street_tiles;
    const layer = L.tileLayer(base.url,{
      maxZoom:19, maxNativeZoom:19, updateWhenIdle:true, keepBuffer:1,
      attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>' +
        (base.german?' · Tiles by <a href="https://openstreetmap.de/germanstyle/">OpenStreetMap DE</a>':'')
    }).on('loading',()=>{
      loaded=0;failed=0;setTileStatus('loading');
      clearTimeout(timeout);
      timeout=setTimeout(()=>{if (!loaded) setTileStatus('failed');},9000);
    })
      .on('tileload',()=>{loaded+=1;setTileStatus('loaded');})
      .on('tileerror',()=>{failed+=1;})
      .on('load',()=>{clearTimeout(timeout);if (!loaded && failed) setTileStatus('failed');})
      .addTo(map.current);
    return ()=>{clearTimeout(timeout);layer.remove();};
  },[osm,data.street_tiles.url]);
  useEffect(()=>{if(place?.source === "OpenStreetMap") setOsm(true);},[place]);
  useEffect(() => {
    const layer = overlay.current;
    layer.clearLayers();
    if (!data) return;
    const point = key => data.nodes[key];
    const road = (points, options) => L.polyline(points,{interactive:false,...options}).addTo(layer);
    if (!osm || tileError) {
      for (const [a,b] of data.edges) {
        road([point(a),point(b)],{color:'#cbdacb',weight:10,opacity:.9});
        road([point(a),point(b)],{color:'#fff',weight:7,opacity:1});
      }
      for (const name of Object.keys(data.sites)) {
        L.marker(point(data.sites[name]),{interactive:false,
          icon:L.divIcon({className:'map-label',html:name,iconSize:[100,16],iconAnchor:[50,-7]})}).addTo(layer);
      }
    }
    function marker(coords, symbol, kind, label, click) {
      if (!coords || !coords.every(Number.isFinite)) return;
      const tooltip = document.createElement('span');
      tooltip.textContent = label;
      const entry = L.marker(coords,{icon:L.divIcon({
        className:'pin '+kind,html:symbol,iconSize:[28,28],iconAnchor:[14,14]
      })}).bindTooltip(tooltip).addTo(layer);
      entry.getElement().dataset.point = coords.join(",");
      if (click) entry.on("click", click);
    }
    const target = mission?.hospital ?? hospital;
    const pickup = mission?.scene ?? scene;
    if (archivedRoute) road(archivedRoute.points,{color:'#ab621c',weight:6,dashArray:'5 7'});
    if (mission?.closure) {
      road(mission.closure.map(point),{color:'#e4524d',weight:7,dashArray:'5 8'});
    }
    const pickupLeg = mission ? (mission.status === "En route to scene" ? mission.leg : mission.unit.leg) :
      preview?.pickup ?? unit?.leg;
    const transportLeg = mission?.status === "En route to hospital" ? mission.leg : preview?.transport ?? target?.leg;
    if (transportLeg?.points?.length>1) {
      road(transportLeg.points,{color:'#fff',weight:10});
      road(transportLeg.points,{color:'#7652b8',weight:5,dashArray:'8 7',className:'route-transport'});
    }
    if (pickupLeg?.points?.length > 1) {
      road(pickupLeg.points,{color:'#fff',weight:9});
      road(pickupLeg.points,{color:'#127d77',weight:5,dashArray:pickupLeg.source==='Simulation fallback'?'5 6':undefined,
        className:'route-pickup'});
    }
    for (const u of data.units) {
      if (u.id !== unit?.id && u.id !== mission?.unit.id) {
        const active = data.missions.find(m=>isActive(m) && m.unit.id===u.id);
        marker(active?.position ?? u.point ?? point(u.node),'✚','unit',u.id+(active?' · On dispatch':u.available?' · Available':' · Unavailable'));
      }
    }
    for (const h of data.hospitals) {
      marker(point(h.node),'H','hospital',h.name+' · '+h.beds+' simulated beds available');
    }
    const mappedHospitals = new Map(realHospitals.map(h=>[h.id,h]));
    if (target?.point) mappedHospitals.set(target.id,target);
    for (const h of mappedHospitals.values()) marker(h.point,h.id===target?.id?'C':'H',h.id===target?.id?'hospital destination':'hospital',h.name+' · availability unverified',
      onHospitalSelect ? ()=>onHospitalSelect(h.id) : undefined);
    const exactScene = mission?.scene_point ?? scenePoint;
    if (exactScene) marker(exactScene,'B','scene','B · Accident location');
    if (pickup != null && point(pickup)) marker(point(pickup),'!','scene','Incident location');
    if (mission || unit) {
      const activePoint = mission?.position ?? unit?.point ?? point(unit?.node);
      const start = mission?.unit?.leg?.points?.[0];
      if (exactScene && start && activePoint.some((value,index)=>value!==start[index])) {
        marker(start,'A','unit','A · Ambulance starting point');
      }
      if (!mission) marker(activePoint,exactScene?'A':'✚','selected',unit.id);
    }
    if (devicePoint) {
      L.circleMarker(devicePoint,{radius:8,color:'#fff',weight:2,fillColor:'#2563eb',fillOpacity:1})
        .bindTooltip('Device location · awaiting confirmation').addTo(layer);
    }
    if (place && (!exactScene || place.point.some((value,index)=>value!==exactScene[index])))
      marker(place.point,'•','search',place.label);
  },[data,mission,unit,hospital,scene,osm,tileError,place,realHospitals,preview,onHospitalSelect,scenePoint,archivedRoute,devicePoint]);
  useEffect(()=>{
    const view = map.current;
    const target = mission?.hospital ?? hospital;
    const pickup = preview?.pickup ?? (mission?.leg ?? unit?.leg);
    const transport = preview?.transport ?? (mission?.status==='En route to hospital' ? null : target?.leg);
    if (devicePoint && !mission) {
      if (place) view.fitBounds([place.point,devicePoint],{padding:[45,45],maxZoom:15,animate:false});
      else view.setView(devicePoint,15,{animate:false});
    } else if (archivedRoute) {
      view.fitBounds(archivedRoute.points,{padding:[45,45],maxZoom:15,animate:false});
    } else if (mission || preview || (!place && pickup?.points?.length>1)) {
      const exact = mission?.scene_point ?? scenePoint ?? data.nodes[mission?.scene ?? scene];
      const start = mission?.position ?? unit?.point ?? data.nodes[unit?.node];
      const destination = target?.point ?? data.nodes[target?.node];
      const focus = [start,exact,destination,...(pickup?.points ?? []),...(transport?.points ?? [])].filter(Boolean);
      if (focus.length>1) view.fitBounds(focus,{padding:[45,45],maxZoom:15,animate:false});
      else if (focus.length) view.setView(focus[0],15,{animate:false});
    } else if (place) view.setView(place.point,15,{animate:false});
    else view.setView(data.center,data.zoom ?? 13,{animate:false});
  },[mission?.id,mission?.status,unit?.id,hospital?.id,place,preview,archivedRoute,data.center[0],data.center[1],data.zoom,scene,devicePoint]);
  useEffect(()=>{
    const old = previousMission.current;
    previousMission.current = mission;
    if (!mission) {ambulanceMarker.current?.remove();ambulanceMarker.current=null;return;}
    const view = map.current;
    if (!ambulanceMarker.current) {
      ambulanceMarker.current = L.marker(mission.position,{zIndexOffset:500,icon:L.divIcon({
        className:'pin selected',html:'✚',iconSize:[28,28],iconAnchor:[14,14]
      })}).addTo(view);
    }
    const marker = ambulanceMarker.current;
    const title = document.createElement('span');
    title.textContent = mission.unit.id+' · Simulated ambulance';
    marker.unbindTooltip().bindTooltip(title);
    function draw(point) {
      if(map.current!==view || !marker.getElement())return;
      marker.setLatLng(point);
      marker.getElement().dataset.point = point.join(',');
      if (isActive(mission) && followRef.current && !view.getBounds().pad(-.18).contains(point)) {
        view.panInside(point,{padding:[45,45],animate:false});
      }
    }
    const same = old?.id===mission.id && isActive(old);
    const advanced = mission.events?.at(-1)?.action==='advance' &&
      old?.position.some((value,index)=>value!==mission.position[index]);
    if (!same || !advanced || mission.status==='Cancelled' ||
        window.matchMedia('(prefers-reduced-motion: reduce)').matches) {draw(mission.position);return;}
    const points = old.leg.points;
    const count = old.status===mission.status ? Math.max(1,points.length-mission.leg.points.length+1) : points.length;
    const path = [...points.slice(0,count),mission.position];
    const lengths = path.slice(1).map((point,index)=>view.distance(path[index],point));
    const distance = lengths.reduce((total,n)=>total+n,0);
    if (!distance) {draw(mission.position);return;}
    let frame;
    const started = performance.now();
    function animate(now) {
      const progress = Math.min(1,(now-started)/850);
      let remaining = distance*progress;
      let index = 0;
      while (index<lengths.length-1 && remaining>=lengths[index]) remaining-=lengths[index++];
      const fraction = lengths[index] ? Math.min(1,remaining/lengths[index]) : 1;
      draw(path[index].map((n,i)=>n+(path[index+1][i]-n)*fraction));
      if (progress<1) frame=requestAnimationFrame(animate);
    }
    frame=requestAnimationFrame(animate);
    return ()=>cancelAnimationFrame(frame);
  },[mission?.id,mission?.status,mission?.position]);

  return <div className="map-wrap">
    <div className={choosingPin?"map choosing-pin":"map"} ref={el} aria-label="Dispatch route map" data-street-status={osm?tileStatus:"off"}/>
    {data.edges.length>0 && <button className="map-toggle" onClick={()=>setOsm(!osm)}><Layers size={15}/>{osm?'Simulation map':'Street map'}</button>}
    {osm && tileStatus==='loading' && <div className="map-note" role="status">Loading streets…</div>}
    {(tileError && osm) && <div className="map-note" role="status">Street tiles unavailable{data.edges.length ? " · simulation roads shown" : ""}</div>}
    {(mission?.leg.source=== 'OSRM' || unit?.leg.source=== 'OSRM' || targetHasStreet(hospital,mission) || place?.source=== 'OpenStreetMap') &&
      <div className="route-credit"><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a> · <a href="https://www.openstreetmap.org/fixthemap">Report map issue</a></div>}
    {mission && isActive(mission) && <button className="secondary tracking-follow" type="button" aria-pressed={follow} onClick={()=>{setFollow(!follow);if(!follow && ambulanceMarker.current)map.current.panTo(ambulanceMarker.current.getLatLng());}}>Follow simulated ambulance</button>}
    <div className="legend"><span><i/> {scenePoint || mission?.scene_point?'A · Ambulance':'Ambulance'}</span><span><i/> {targetHasStreet(hospital,mission) || hospital?.point || mission?.hospital?.point?'C · Destination':'Hospital'}</span><span><i/> {scenePoint || mission?.scene_point?'B · Accident':'Incident'}</span></div>
  </div>;
}

function PatientFields({details,onChange}) {
  return <>
    <label className="field">Patient name<input value={details.patient_name} maxLength={100} onChange={e=>onChange('patient_name',e.target.value)}/></label>
    <label className="field">Contact<input type="tel" value={details.patient_contact} maxLength={40} onChange={e=>onChange('patient_contact',e.target.value)}/></label>
    <label className="field">Incident notes<textarea rows={3} value={details.notes} maxLength={500} onChange={e=>onChange('notes',e.target.value)}/></label>
  </>;
}

function App({user,onSignedOut}) {
  const canDispatch = user.role === 'dispatcher';
  const isSuper = user.role === 'super_admin';
  const canManage = isSuper || user.role === 'administrator';
  const isCrew = user.role === 'crew';
  const roleName = {super_admin:'Super Admin',dispatcher:'Emergency operator',administrator:'Administrator',supervisor:'Supervisor',crew:'Ambulance personnel'}[user.role];
  const overview = isCrew ? 'Assigned dispatches' : canDispatch ? 'Dispatch overview' : 'Operations overview';
  const [data,setData] = useState(null);
  const [refreshIndex,setRefreshIndex] = useState(0);
  const [auditIndex,setAuditIndex] = useState(0);
  const [tab,setTab] = useState(overview);
  const [selectedCity,setCity] = useState('');
  const [form,setForm] = useState(initial);
  const [addressRevision,resetAddress] = useState(0);
  const [requestId,setRequestId] = useState('');
  const savingRequest=useRef(false);
  const [severityDraft,setSeverityDraft] = useState(null);
  const [archivedRoute,setArchivedRoute] = useState(null);
  const [plan,setPlan] = useState(null);
  const [unitId,setUnit] = useState('');
  const [hospitalId,setHospital] = useState('');
  const [missionId,setMission] = useState('');
  const [patientDraft,setPatientDraft] = useState(null);
  const [traffic,setTraffic] = useState('Heavy');
  const [working,setWorking] = useState(false);
  const [notice,setNotice] = useState('');
  const [error,setError] = useState('');
  const [assistantOpen,setAssistantOpen] = useState(false);
  const [publicReports,setPublicReports] = useState(null);
  const [readReports,setReadReports] = useState(()=>{try{return new Set(JSON.parse(sessionStorage.getItem('pulse-read-'+user.username)||'[]'));}catch{return new Set();}});
  const [reportSound,setReportSound] = useState(()=>sessionStorage.getItem('pulse-muted-'+user.username)!=='true');
  const [audioReady,setAudioReady]=useState(false);
  const reviewPanel=useRef(null);
  const scrollReview=useRef(false);
  const audioContext=useRef(null);
  const seenReports=useRef(null);
  const pendingReports=(publicReports ?? []).filter(r=>r.status==='Pending Review');
  const unreadReports=pendingReports.filter(r=>!readReports.has(r.id));
  useEffect(()=>{sessionStorage.setItem('pulse-read-'+user.username,JSON.stringify([...readReports]));},[readReports,user.username]);
  useEffect(()=>{
    if (!publicReports) return;
    const ids=new Set(publicReports.map(r=>r.id));
    const fresh=seenReports.current && pendingReports.some(r=>!seenReports.current.has(r.id));
    seenReports.current=new Set([...(seenReports.current ?? []),...ids]);
    if(fresh && reportSound && audioContext.current?.state==='running'){
      const ctx=audioContext.current, oscillator=ctx.createOscillator(), gain=ctx.createGain();
      oscillator.frequency.value=660;gain.gain.value=.10;oscillator.connect(gain);gain.connect(ctx.destination);
      oscillator.start();oscillator.stop(ctx.currentTime+.18);
    }
  },[publicReports,reportSound]);
  async function unlockAudio(){
    try{audioContext.current ??= new AudioContext();await audioContext.current.resume();setAudioReady(audioContext.current.state==='running');}catch{setAudioReady(false);}
  }
  useEffect(()=>{
    if(!canDispatch || !reportSound || audioReady)return;
    const unlock=()=>unlockAudio();
    document.addEventListener('pointerdown',unlock);document.addEventListener('keydown',unlock);
    return ()=>{document.removeEventListener('pointerdown',unlock);document.removeEventListener('keydown',unlock);};
  },[canDispatch,reportSound,audioReady]);
  useEffect(()=>()=>{audioContext.current?.close().catch(()=>{});},[]);
  async function toggleReportSound(){
    const enabled=!reportSound;setReportSound(enabled);sessionStorage.setItem('pulse-muted-'+user.username,String(!enabled));
    if(enabled)await unlockAudio();
  }
  const [linkedReport,setLinkedReport] = useState(null);
  const [reviewReason,setReviewReason] = useState('');
  const [correction,setCorrection] = useState(null);
  const reportPoint = linkedReport?.corrected_point ?? linkedReport?.point;
  const [choosingPin,setChoosingPin] = useState(false);
  const [place,setPlace] = useState(null);
  const [routePreview,setPreview] = useState(null);
  const analysisRequest = useRef(null);
  const [analyzing,setAnalyzing] = useState(false);
  useEffect(()=>()=>analysisRequest.current?.abort(),[]);
  const [hospitalPage,setHospitalPage] = useState(0);
  const [hospitalComparison,setHospitalComparison] = useState({point:null, requirements:[]});
  const comparisonPoint = plan?.point?.join(',') ?? null;
  const mappedRequirements = hospitalComparison.point===comparisonPoint ? hospitalComparison.requirements : [];
  const [area,setArea] = useState(null);
  const [searchingArea,setSearchingArea] = useState(false);
  const [loadingRoute,setLoadingRoute] = useState(false);
  const [playing,setPlaying] = useState(false);
  const [fleetBase,setFleetBase] = useState(null);
  const [confirmArea,setConfirmArea] = useState(false);
  const [events,setEvents] = useState(null);
  const [activity,setActivity] = useState([]);
  const [sync,setSync] = useState('Connecting');
  const addressRef = useRef(null);
  const [device,setDevice] = useState(null);
  const [deviceMessage,setDeviceMessage] = useState('');
  const locating = useRef(null);
  useEffect(()=>()=>locating.current?.abort(),[]);
  const cities = data?.cities ?? {};
  const missions = data?.missions ?? [];
  const crewActive = isCrew ? missions.find(item=>item.unit.id===user.unit_id && isActive(item)) : null;
  const mission = isCrew && tab===overview ? crewActive : missions.find(item=>item.id===missionId);
  const city = (isCrew && crewActive?.city) || (Object.hasOwn(cities,selectedCity) ? selectedCity : Object.keys(cities)[0]);
  const graph = cities[city];
  const units = useMemo(()=>(data?.units ?? []).filter(item=>isCrew || item.city===city),[data,city,isCrew]);
  const hospitals = useMemo(()=>(data?.hospitals ?? []).filter(item=>item.city===city),[data,city]);
  const active = missions.filter(item=>isActive(item) && (isCrew || item.city===city));
  const mapData = useMemo(()=>graph && {...graph, units, hospitals, street_tiles:data.street_tiles,
    center: isCrew ? (units[0]?.point ?? graph.nodes[units[0]?.node] ?? graph.center) : graph.center,
    zoom: isCrew && units.length ? 14 : graph.zoom,
    missions:data.missions.filter(item=>item.city===city)},[graph,units,hospitals,data,city,isCrew]);
  const preview = routePreview?.plan===plan && routePreview.unitId===unitId && routePreview.hospitalId===hospitalId
    ? routePreview.value : null;
  function invalidatePlan() {
    analysisRequest.current?.abort();
    analysisRequest.current = null;
    setAnalyzing(false);
    setPlan(null);
    setUnit("");setHospital("");
    setPreview(null);
    setLoadingRoute(false);
  }
  function changeCity(value) {
    resetAddress(n=>n+1);
    setRequestId("");
    invalidatePlan();
    setArea(null);
    setCity(value);
    setChoosingPin(false);
    setForm(previous=>({...previous,point:null,pin_node:null,temporary_fleet:false}));
    setLinkedReport(null);
    setPlace(null);
    setMission('');
    change('location','');
  }

  const incidentPoint = form.point ?? reportPoint;
  const incidentPayload = ()=>({...form,observations_reviewed:form.observations_reviewed && observationsKnown(form),city:linkedReport?.city ?? (requestId && form.report_id ? form.city : city),report_id:linkedReport?.id ?? form.report_id,reviewed_point:reportPoint ?? form.reviewed_point,request_id:requestId || undefined});
  useEffect(()=>{
    if (!canDispatch || !incidentPoint || mission) return;
    const controller = new AbortController();
    setArea(null);
    setSearchingArea(true);
    api('/geography/hospitals','POST',{point:incidentPoint},controller.signal).then(result=>{
      if (controller.signal.aborted) return;
      setArea(result);
      setCity(result.city ?? 'geographic');
    }).catch(()=>{
      if (!controller.signal.aborted) setArea({hospitals:[],warning:'unavailable'});
    }).finally(()=>{if (!controller.signal.aborted) setSearchingArea(false);});
    return ()=>controller.abort();
  },[canDispatch,incidentPoint,mission?.id]);

  useEffect(()=>{
    if (mission || plan?.mode!=='geographic' || !unitId || !hospitalId) return;
    const request = new AbortController();
    setLoadingRoute(true);
    setPreview(null);
    api('/missions/preview','POST',{...incidentPayload(),unit_id:unitId,hospital_id:hospitalId},request.signal)
      .then(route=>{if (!request.signal.aborted) setPreview({plan,unitId,hospitalId,value:route});})
      .catch(err=>{if (!request.signal.aborted) setError(err.message);})
      .finally(()=>{if (!request.signal.aborted) setLoadingRoute(false);});
    return ()=>request.abort();
  },[mission?.id,plan,unitId,hospitalId]);

  useEffect(()=>{
    if (!playing || !mission || !['En route to scene','En route to hospital'].includes(mission.status) || (mission.crew_controlled && !isCrew) || !isActive(mission) || working || tab!==overview) return;
    const timer = setTimeout(()=>update('advance'),1400);
    return ()=>clearTimeout(timer);
  },[playing,mission,working,tab,overview]);

  function chooseHospital(id) {
    const index = plan?.hospitals.findIndex(item=>item.id===id) ?? -1;
    if (index<0) return;
    setHospital(id);
    setHospitalPage(Math.floor(index/6));
  }

  const showRealHospitals = Boolean(incidentPoint || mission?.scene_point);
  const areaPoint = area && incidentPoint && area.hospitals;
  const nearbyHospitalCount = plan?.mode==='geographic' ? plan.hospitals.length :
    areaPoint && !area.warning ? area.hospitals.length : null;
  const nearbyUnits = plan?.mode==='geographic' ? plan.units.length :
    incidentPoint && !mission ? area?.available_units : units.filter(unit=>unit.available).length;
  const operatorMap = mapData && canDispatch && showRealHospitals ? {...mapData,hospitals:[]} : mapData;
  const unit = plan?.units.find(u=>u.id===unitId);
  const hospital = plan?.hospitals.find(h=>h.id===hospitalId);
  const refresh = async () => {
    const latest = await api('/state');
    setData(latest);
    return latest;
  };

  const handleError = useCallback(err=>{
    if (err.status === 401) onSignedOut();
    else setError(err.message);
  },[onSignedOut]);
  const refreshNotifications = async()=>setEvents(await api('/notifications'));
  useEffect(() => {
    if (working) return;
    let stopped = false;
    let pending = false;
    async function poll() {
      if (pending || document.hidden) return;
      pending = true;
      try {
        const signal = AbortSignal.timeout(8000);
        const paths = ['/state','/notifications','/activity'];
        // Public reports are polled independently of state and long-running dispatch work.
        const [latest,inbox,feed,reports] = await Promise.all(paths.map(path=>api(path,'GET',undefined,signal)));
        if (stopped) return;
        setData(previous=>previous?.revision===latest.revision?previous:latest);
        setEvents(inbox);
        setActivity(feed);

        setSync('Auto-refresh on');
      } catch (err) {
        if (stopped) return;
        if (err.status===401) handleError(err);
        else setSync('Updates paused · retrying');
      } finally {pending=false;}
    }
    poll();
    const timer = setInterval(poll,5000);
    document.addEventListener('visibilitychange',poll);
    return ()=>{stopped=true;clearInterval(timer);document.removeEventListener('visibilitychange',poll);};
  },[working,handleError,canDispatch]);
  useEffect(()=>{
    if(!canDispatch)return;
    let closed=false, pending=false;
    async function pollReports(){
      if(closed || pending || document.hidden)return;
      pending=true;
      try{const reports=await api('/public/queue','GET',undefined,AbortSignal.timeout(8000));if(!closed)setPublicReports(reports);}
      catch(err){if(!closed && err.status===401)handleError(err);}
      finally{pending=false;}
    }
    pollReports();const timer=setInterval(pollReports,3000);
    document.addEventListener('visibilitychange',pollReports);
    return ()=>{closed=true;clearInterval(timer);document.removeEventListener('visibilitychange',pollReports);};
  },[canDispatch,handleError]);
  function signOut() {
    run(async()=>{
      await api('/auth/logout','POST');
      onSignedOut();
    });
  }
  function change(key,value) {
    setForm(pre=>({...pre,[key]:value,...(observationKeys.includes(key)?{observations_reviewed:false}:{})}));
    if (!['patient_name','patient_contact','notes'].includes(key)) invalidatePlan();
  }
  function selectPlace(item) {
    clearDevice();
    if (!linkedReport && item) setCity(cities[item.city] ? item.city : 'geographic');
    setPlace(item);
    setArea(null);
    if (canDispatch && !mission && !linkedReport) {
      setForm(previous=>({...previous,point:item?.point ?? null,location:item?.label || (item?.source==='device'?'Device location (address unavailable)':''),pin_node:null,temporary_fleet:false,
        traffic:item?.point && previous.traffic==='Road closure'?'Clear':previous.traffic}));
      invalidatePlan();
    }
  }
  function detectLocation() {
    if (!navigator.geolocation) {setDeviceMessage('Device location is unavailable. Search for the accident address.');return;}
    locating.current?.abort();
    const controller = new AbortController();
    locating.current=controller;
    setDevice(null);
    setDeviceMessage('Waiting for device location permission…');
    navigator.geolocation.getCurrentPosition(async ({coords})=>{
      if (controller.signal.aborted) return;
      const point = [coords.latitude,coords.longitude];
      if (point[0]<6.5 || point[0]>37.5 || point[1]<68 || point[1]>97.5) {
        setDeviceMessage('Device location is outside the India map region. Search for the accident address.');
        return;
      }
      setDevice({point,accuracy:coords.accuracy,label:null,resolving:true});
      setDeviceMessage('Fetching detected address...');
      try {
        const result=await api('/public/map/reverse','POST',{latitude:point[0],longitude:point[1]},
          AbortSignal.any([controller.signal,AbortSignal.timeout(9000)]));
        if (!controller.signal.aborted) {setDevice(current=>current && {...current,label:result.label || null,resolving:false});setDeviceMessage(result.label?'Review the approximate detected address before confirming.':'Address could not be resolved. Confirm coordinates or search manually.');}
      } catch {if (!controller.signal.aborted) {setDevice(current=>current && {...current,resolving:false});setDeviceMessage('Address could not be resolved. Confirm coordinates or search manually.');}}
    },error=>{
      if (controller.signal.aborted) return;
      setDeviceMessage(error.code===1?'Location permission denied. Search for the accident address.':
        error.code===3?'Device location timed out. Try again or search for the address.':
        'Device location is unavailable. Search for the accident address.');
    },{enableHighAccuracy:true,timeout:8000,maximumAge:0});
  }
  function clearDevice() {
    locating.current?.abort();
    setDevice(null);
    setDeviceMessage('');
  }
  function selectMapPin({lat,lng}) {
    if (lat<6.5 || lat>37.5 || lng<68 || lng>97.5) {
      setError('Choose a location in the India map region.');
      return;
    }
    setError('');
    setChoosingPin(false);
    if (linkedReport) {setCorrection([lat,lng]);return;}
    selectPlace({point:[lat,lng],label:'Selected map pin',source:'OpenStreetMap'});
  }
  function newIncident() {
    setHospitalComparison({point:null,requirements:[]});
    clearDevice();
    resetAddress(n=>n+1);
    setRequestId("");
    setArchivedRoute(null);
    setChoosingPin(false);
    setPlaying(false);
    setLinkedReport(null);
    setPlace(null);
    setTab(overview);
    setForm({...initial});
    setMission('');
    invalidatePlan();
    setArea(null);
    setError('');
    requestAnimationFrame(()=>addressRef.current?.querySelector("input")?.focus());
  }
  function openMission(m) {
    if (isCrew) {
      setMission(m.id);
      setTab(isActive(m) ? overview : 'Incident history');
      return;
    }
    setRequestId("");
    setSeverityDraft(null);
    setArchivedRoute(null);
    setPlaying(false);
    setChoosingPin(false);
    setLinkedReport(null);
    setPlace(null);
    if (m.city !== city) changeCity(m.city);
    setMission(m.id);
    setTraffic(m.traffic);
    invalidatePlan();
    setPatientDraft(null);
    setTab(overview);
    setError('');
  }
  async function run(action, message) {
    setWorking(true);
    setNotice('');
    setError('');
    try {await action();if (message) setNotice(message);}
    catch (err) {setPlaying(false);handleError(err);}
    finally {setWorking(false);}
  }
  function evaluate(event) {
    event.preventDefault();
    if (!(requestId || linkedReport || form.point || form.pin_node!==null || form.location)) {
      setError('Select a result from the accident address search or choose a map pin.');
      addressRef.current?.querySelector("input")?.focus();
      return;
    }
    if (form.severity_override && form.severity_override.reason.trim().length<3) {
      setError('Enter a reason of at least three characters for the override.');
      return;
    }
    analyze(incidentPayload());
  }
  function analyze(payload) {
    invalidatePlan();
    const controller = new AbortController();
    analysisRequest.current = controller;
    setAnalyzing(true);
    setError('');
    api('/recommend','POST',payload,controller.signal).then(result=>{
      if (analysisRequest.current!==controller || controller.signal.aborted) return;
      setPlan(result);
      setUnit('');
      setHospital('');
      setHospitalPage(0);
    }).catch(err=>{
      if (analysisRequest.current===controller && !controller.signal.aborted) handleError(err);
    }).finally(()=>{
      if (analysisRequest.current===controller) {
        analysisRequest.current=null;
        setAnalyzing(false);
      }
    });
  }
  function saveRequest() {
    if(savingRequest.current || requestId)return;
    if (!(incidentPoint || linkedReport || form.location || form.pin_node!==null)) {
      setError('Select an accident location before saving.');
      return;
    }
    if (form.severity_override && form.severity_override.reason.trim().length<3) {
      setError('Enter a reason of at least three characters for the override.');
      return;
    }
    savingRequest.current=true;
    run(async()=>{
      const payload=incidentPayload();
      try{
        const record=await api('/incidents','POST',payload);
        setRequestId(record.id);
        await refresh();
      }catch(err){
        if(err.status!==409 || !payload.report_id)throw err;
        const latest=await refresh();
        const existing=latest.requests?.find(item=>item.report_id===payload.report_id && item.status==='Awaiting dispatch');
        if(!existing)throw err;
        resumeRequest(existing);
      }
    },'Emergency request saved. You can resume it from Incident history.').finally(()=>{savingRequest.current=false;});
  }
  function resumeRequest(record) {
    newIncident();
    setRequestId(record.id);
    setForm({...initial,...record.intake,...observationsFrom(record.intake),observations_reviewed:false});
    setCity(record.intake.city);
    if (record.report_id) {
      const report = publicReports?.find(item=>item.id===record.report_id);
      if (report) setLinkedReport(report);
    }
    if (record.intake.point || record.report_id) {
      setPlace({point:record.scene_point,label:record.location,source:'OpenStreetMap'});
    }
  }
  function dispatch() {
    if (!unit || !hospital || (plan?.mode==="geographic" && (!preview || loadingRoute))) {setError("Select both resources and wait for the route preview before confirming allocation.");return;}
    run(async()=>{
      const result = await api('/missions','POST',{...incidentPayload(),unit_id:unitId,hospital_id:hospitalId});
      if(linkedReport)setPublicReports(previous=>(previous ?? []).filter(report=>report.id!==linkedReport.id));
      openMission(result);
      await refresh();
      setPlaying(false);
    }, 'Dispatch confirmed.');
  }
  function update(action) {
    if (action!=='advance') setPlaying(false);
    run(async()=>{
      await api('/missions/'+(mission?.id ?? missionId),'PATCH',{action,traffic});
      await refresh();
      if(action==='start' || action==='start_hospital')setPlaying(true);
      if(action==='complete'){setMission(mission.id);setTab('Incident history');}
    });
  }
  function reviewReport(report, decision) {
    run(async()=>{
      const reviewed = await api('/public/queue/'+report.id,'PATCH',{decision,reason:reviewReason,point:correction});
      setPublicReports(previous=>(previous ?? []).flatMap(item=>item.id!==report.id?[item]:
        ['Verified','Pending Review'].includes(reviewed.status)?[reviewed]:[]));
      if (['Verified','Pending Review'].includes(reviewed.status)) prepareReport(reviewed);
      else {newIncident();setTab('Public Reports');}
    },'Report review saved.');
  }
  function prepareReport(report) {
    scrollReview.current=true;setError('');setNotice('');setArchivedRoute(null);
    const existing=data?.requests?.find(item=>item.report_id===report.id && item.status==='Awaiting dispatch');
    if(existing){setReadReports(previous=>new Set([...previous,report.id]));resumeRequest(existing);setLinkedReport(report);return;}
    setReadReports(previous=>new Set([...previous,report.id]));
    clearDevice();setPlaying(false);
    changeCity(report.city);
    setForm({...initial,category:reportCategory[report.assistance],...observationsFrom(report.patient_condition ?? report.confirmed_extraction?.observations),observations_reviewed:false,
      description:report.description.slice(0,500),location:report.location_label || 'Reported pin',patient_contact:(report.contact ?? '').slice(0,40),notes:report.description.slice(0,500)});
    setReviewReason('');
    setCorrection(null);
    setLinkedReport(report);
    setPlace({point:report.corrected_point ?? report.point,label:report.location_label || 'Reported pin',source:'OpenStreetMap'});
    setTab(overview);
  }
  useEffect(()=>{
    if (!linkedReport || mission || tab!==overview) return;
    if(form.severity_override && form.severity_override.reason.trim().length<3){setError('Enter an override reason of at least three characters, or turn off manual override.');return;}
    // Unreviewed reports may load travel recommendations; the backend must not classify them.
    analyze({...incidentPayload(),observations_reviewed:form.observations_reviewed && observationsKnown(form)});
    return ()=>analysisRequest.current?.abort();
  },[linkedReport,tab,form.category,form.alert,form.breathing_issue,form.bleeding,form.mobility,form.observations_reviewed,form.traffic,form.temporary_fleet,form.severity_override]);

  useEffect(()=>{
    if(!scrollReview.current || !linkedReport || tab!==overview)return;
    scrollReview.current=false;
    requestAnimationFrame(()=>{reviewPanel.current?.scrollIntoView({block:'start',behavior:'smooth'});reviewPanel.current?.focus({preventScroll:true});});
  },[linkedReport,tab,overview]);
  const nav = isCrew ? [[overview,LayoutDashboard],['Incident history',History]] :
    [[overview,LayoutDashboard],['Ambulance fleet',Ambulance],
    ['Hospitals',Building2],['Incident history',History],['Model evaluation',Activity]];
  if (canDispatch) nav.push(['Public Reports',ClipboardList]);
  if (canManage) nav.push(['Analytics and reports',ChartNoAxesColumn],['User Management',UserRound]);
  nav.push(['Notifications',Bell],['Help Center',LifeBuoy],['Profile and settings',UserRound]);
  const unread = events?.filter(event=>!event.read).length ?? 0;
  return <div className="shell role-workspace" data-workspace={isCrew?"crew":canDispatch?"operator":canManage?"admin":"supervisor"}>
    <aside className="sidebar">
      <Brand/>
      <nav aria-label="Workspace">{nav.map(([name,Icon])=>
        <button key={name} onClick={()=>setTab(name)} aria-current={tab===name?'page':undefined} className={tab===name?'active':''}><Icon size={18}/>{name}{name==='Public Reports' && unreadReports.length>0 && <span className="count" aria-label={unreadReports.length+' unread reports'}>{unreadReports.length}</span>}{name==='Notifications' && unread>0 && <span className="count" aria-label={unread+' unread'}>{unread}</span>}</button>
      )}</nav>
      <select className="mobile-nav" aria-label="Workspace view" value={tab} onChange={event=>setTab(event.target.value)}>{nav.map(([name])=><option key={name}>{name}</option>)}</select>
      <div className="environment"><i/><div>Academic simulation<small>Simulated dispatch workspace</small></div></div>
    </aside>
    <main>
      <header className="topbar">
        <div className="city-context"><Radio size={15}/>
          {isCrew || !graph ? <span>{graph?.name ?? 'Multi-city simulation'}</span> :
            <select aria-label="Workspace city" value={city} disabled={working} onChange={event=>changeCity(event.target.value)}>
              {Object.entries(cities).map(([id,entry])=><option key={id} value={id}>{entry.name}</option>)}
            </select>}
        </div>
        <div className="account">{canDispatch && <button className="icon-button" type="button" onClick={toggleReportSound}
          aria-label={reportSound?'Mute emergency alerts':'Unmute emergency alerts'} aria-pressed={!reportSound}
          title={reportSound?(audioReady?'Emergency sound on':'Sound on after first interaction'):'Emergency sound muted'}>{reportSound?<Volume2 size={20}/>:<VolumeX size={20}/>}</button>}<span className="avatar" aria-hidden="true">{user.username.slice(0,2).toUpperCase()}</span>
          <div><strong>{user.username}</strong><small>{roleName}</small></div>
          <button className="icon-button" type="button" onClick={signOut} disabled={working} aria-label="Sign out" title="Sign out"><LogOut size={17}/></button>
        </div>
      </header>
      <Assistant open={assistantOpen} setOpen={setAssistantOpen} dock={tab==='Help Center'} canDispatch={canDispatch} mission={mission}
        onHelp={()=>{setAssistantOpen(false);setTab('Help Center');}} onError={handleError}/>
      <div className="content">
        <div className="page-head"><div><h1>{tab}</h1><p>{tab===overview?(isCrew?'Review your assignment, follow the route and confirm each simulated journey stage.':canDispatch?'Review incoming reports and allocate simulated ambulances and destinations.':'Monitor the simulation and manage fleet, staff and operational records.'):'AI-Driven Emergency Ambulance Routing'}</p></div>
          <div className="page-actions">
            <span className="sync-label">{sync}</span>
            <button className="secondary" onClick={()=>run(async()=>{await refresh();setRefreshIndex(index=>index+1);})} disabled={working}><RefreshCw size={15}/>Refresh</button>
            {canDispatch && <button className="primary" onClick={newIncident}><Plus size={17}/>New incident</button>}
          </div></div>
        {!data && !error && <p className="loading" role="status">Loading workspace…</p>}
        {notice && <div role="status" className="success">{notice}</div>}
        {error && <div role="alert" className="error">{error}<button aria-label="Dismiss error" onClick={()=>setError('')}><X size={17}/></button></div>}
        {tab===overview && <>
          {canManage && <nav className="management-shortcuts" aria-label="Administration shortcuts">
            <button className="secondary" onClick={()=>setTab('Ambulance fleet')}><Ambulance size={17}/>Manage fleet</button>
            <button className="secondary" onClick={()=>setTab('User Management')}><UserRound size={17}/>Manage staff</button>
            <button className="secondary" onClick={()=>setTab('Analytics and reports')}><ChartNoAxesColumn size={17}/>Open analytics</button>
          </nav>}
          {canDispatch && <section className={'card incoming-alert'+(unreadReports.length?' incoming-new':'')} aria-label="Incoming public reports">
            <div className="incoming-heading"><div><h2><Siren size={20}/> Incoming simulated emergency reports</h2><p>{pendingReports.length} pending review across all locations · {unreadReports.length} unread</p></div>
              <span className="detail" role="status">{!reportSound?"Sound muted":audioReady?"Sound on":"Sound available after first interaction"}</span></div>
            {pendingReports.slice(0,3).map(report=><div className="incoming-row" key={report.id}><div><strong>{report.location_label || 'Reported map pin'}</strong><small>{report.assistance} · {cities[report.city]?.name || report.city} · {new Date(report.created_at).toLocaleTimeString()} {readReports.has(report.id)?'':'· New'}</small></div><button type="button" className="primary" disabled={working} onClick={()=>prepareReport(report)}>Review & Allocate Resources</button></div>)}
            <button type="button" className="link-button" onClick={()=>setTab('Public Reports')}>View all public reports</button>
          </section>}
          <div className="stats" id="dispatch-recommendation-start">
            <Stat icon={Siren} label={canDispatch?"Active incidents (workspace)":"Active incidents"} value={data?active.length:'–'} color="orange"/>
            <Stat icon={Ambulance} label={isCrew?"Assigned unit":"Available simulated ambulances"} value={isCrew?user.unit_id:nearbyUnits ?? '—'} color="teal"/>
            <Stat icon={Building2} label={isCrew?"Completed dispatches":canDispatch?"Nearby mapped hospitals":"Simulated hospital inventory"} value={isCrew?missions.filter(m=>m.status==='Completed').length:canDispatch?nearbyHospitalCount ?? '—':hospitals.length} color="blue"/>
            <Stat icon={Clock3} label={mission?"Current simulated leg ETA":"Estimated pickup time"} value={mission && isActive(mission)? mission.leg.eta+' min':unit?unit.leg.eta+' min':'—'} color="purple"/>
          </div>
                {canDispatch && analyzing && <p role="status" className="detail">Discovering nearby mapped hospitals and calculating simulated recommendations...</p>}
                {plan?.mode==='geographic' && <section className="recommendation operator-recommendation">
                  <div className="mission-title"><h3>Review recommendations</h3>
                    <b className={'severity '+severityClass(plan.severity)}>{plan.severity ?? "Unspecified"}</b>
                  </div>
                  <p className="detail">Academic simulation prediction · {plan.predicted_severity ?? "Prediction Unavailable"}{plan.severity && plan.predicted_severity!==plan.severity ? " · Operator-selected simulated severity: "+plan.severity : ""}</p>
                  <p className="detail">{plan.predicted_severity?"Uses reviewed patient observations.":"No academic prediction is available without complete, reviewed observations. Manual simulated resource selection remains available."} Simulated traffic: {form.traffic}.</p>
                  <div className="allocation-columns"><div className="allocation-choice"><h4>Available simulated ambulances</h4>{plan.units.length ? <>
                    <label className="field">Select Ambulance<select aria-label="Select Ambulance" value={unitId} onChange={event=>setUnit(event.target.value)}>
                      <option value="">Select an ambulance</option>
                      {plan.units.map(unit=><option value={unit.id} key={unit.id}>{unit.id}{unit.id===plan.units[0].id?" (Recommended)":""} · {unit.leg.eta} min · {unit.leg.km.toFixed(1)} km</option>)}
                    </select></label>
                    <p className="detail">Recommended {plan.units[0].id} · {plan.units[0].type} · ranked by estimated pickup time with distance and selected simulated traffic considered.</p>
                    {plan.temporary_fleet && <span className="tag">Temporary simulated fleet</span>}
                  </>:<p className="detail">{plan.fleet_configured ?
                    'Local ambulances are reserved, out of service, or lack the required simulated capability.' :
                    'Fleet coverage issue: No configured simulated fleet covers this incident. Ask an Administrator to configure resources or authorize a temporary fleet.'}</p>}
                  </div><div className="allocation-choice"><h4>Nearby real hospitals</h4>
                  <p className="detail">Mapped locations only. Medical suitability, capacity and emergency availability are unverified. Candidates are ranked by estimated travel time and distance.</p>
                  {plan.discovery_warning && <p role="status">{plan.discovery_warning==="cached_map_data"?"Showing saved OpenStreetMap hospital records from 15 December 2026. Live discovery unavailable; availability and suitability are unverified.":"Hospital discovery is temporarily unavailable. No hospital results have been invented."}</p>}
                  {!plan.hospitals.length && !plan.discovery_warning && <p>No mapped hospitals returned within {plan.radius_km} km.</p>}
                  {(!plan.hospitals.length || plan.discovery_warning) && <button type="button" className="secondary" disabled={analyzing || working} onClick={()=>analyze(incidentPayload())}>Retry hospital discovery</button>}
                  {plan.hospitals.length>0 && <>
                    <fieldset>
                      <legend>Compare mapped department tags</legend>
                      <p className="detail">Select services to compare. Tags are unverified. A missing tag leaves the service unknown.</p>
                      <div className="page-actions">{['Emergency','ICU','Trauma'].map(service=><label key={service}>
                        <input type="checkbox" checked={mappedRequirements.includes(service)} onChange={event=>setHospitalComparison({
                          point:comparisonPoint,requirements:event.target.checked
                            ? [...mappedRequirements,service] : mappedRequirements.filter(item=>item!==service)
                        })}/> {service}
                      </label>)}</div>
                    </fieldset>
                    <label className="field">Select Hospital<select aria-label="Select Hospital" value={hospitalId} onChange={e=>e.target.value?chooseHospital(e.target.value):setHospital("")}><option value="">Select a hospital</option>{plan.hospitals.map((h,i)=><option key={h.id} value={h.id}>{h.name}{i===0?" (Fastest estimate)":""}</option>)}</select></label>
                    <fieldset><legend>{plan.hospitals.length} mapped hospitals within {plan.radius_km} km</legend>
                      <div className="hospital-options" tabIndex={0} aria-label="Mapped hospital options">
                        {plan.hospitals.slice(hospitalPage*6,hospitalPage*6+6).map(h=>
                          <label className={'hospital-pick'+(hospitalId===h.id?' selected':'')} key={h.id}>
                            <input type="radio" name="destination" checked={hospitalId===h.id} onChange={()=>chooseHospital(h.id)}/>
                            <span><strong>{h.name}{h.id===plan.hospitals[0].id?" · Fastest estimate":""}</strong><small>{h.leg.km.toFixed(1)} km · {h.leg.road_eta ?? h.leg.eta} min
                              {h.leg.source==='OSRM'?' by road':' · simulation fallback'}</small>
                              {mappedRequirements.length>0 && <small>{mappedServiceComparison(h.departments,mappedRequirements)
                                .map(({requirement,listed})=>requirement+' · '+(listed?'Mapped tag':'Unknown')).join(' / ')}</small>}</span>
                          </label>)}
                      </div>
                      {plan.hospitals.length>6 && <div className="page-actions">
                        <button type="button" className="secondary" disabled={!hospitalPage} onClick={()=>setHospitalPage(n=>n-1)}>Previous</button>
                        <small>Page {hospitalPage+1} of {Math.ceil(plan.hospitals.length/6)}</small>
                        <button type="button" className="secondary" disabled={(hospitalPage+1)*6>=plan.hospitals.length} onClick={()=>setHospitalPage(n=>n+1)}>Next</button>
                      </div>}
                    </fieldset>
                    {hospital && <div className="selected-destination"><small>Selected destination</small><HospitalDetails hospital={hospital} showReason/></div>}
                  </>}
                  </div></div>{plan.route_warning && <p className="detail">Fallback estimates are labeled simulated.</p>}
                  <GeographicCredit/>
                  {(!unit || !hospital || !preview) && <p className="detail">
                    {!unit ? 'Dispatch requires an eligible simulated ambulance.' : !hospital ? 'Select a listed hospital to continue.' :
                      loadingRoute ? 'Preparing the two route legs before dispatch.' : 'The route preview must be available before dispatch.'}
                  </p>}
                  {plan.predicted_severity && <details><summary>Historical pattern context</summary><PatternSummary plan={plan}/></details>}
                </section>}

          <div className={'board'+(canDispatch?' operator-workflow':'')+(isCrew?' crew-workflow':'')}>
            <section className="card map-card">
              <div className="card-head"><div><h2>Operations map</h2><p>Units, hospitals and simulated routes</p></div><span className="tag"><i/>{mission?.leg.source ?? unit?.leg.source ?? 'Simulation'}</span></div>
              {!canDispatch && mapData && !mission && <PlaceSearch selected={place} onSelect={selectPlace}
                onClear={()=>selectPlace(null)} onError={handleError}/>}
              {operatorMap && <>
                <RoadMap devicePoint={!mission?device?.point:null} data={operatorMap} mission={mission} unit={unit} hospital={hospital} scene={plan?.scene ?? form.pin_node ?? graph.sites[form.location]} scenePoint={incidentPoint} place={place}
                  choosingPin={choosingPin} onPin={selectMapPin}
                  realHospitals={incidentPoint ? plan?.hospitals ?? area?.hospitals ?? [] : []} preview={preview}
                  onHospitalSelect={plan?.mode==='geographic'?chooseHospital:undefined} archivedRoute={archivedRoute}/>
                {plan?.mode==='geographic' && <div className="panel-body route-summary">
                  {loadingRoute && <p role="status">Calculating both route legs…</p>}
                  {preview && <>
                    <div className="route-leg pickup"><strong>A · Ambulance → Accident</strong>
                      <span>{preview.pickup.km.toFixed(1)} km · {preview.pickup.eta} min simulated ETA · {preview.pickup.source}</span></div>
                    <div className="route-leg transport"><strong>B · Accident → Hospital</strong>
                      <span>{preview.transport.km.toFixed(1)} km · {preview.transport.eta} min simulated ETA · {preview.transport.source}</span></div>
                    <p><strong>Combined simulated ETA · {preview.combined_eta} min</strong></p>
                  </>}
                  {!hospital && <p className="detail">Select a hospital in Review recommendations to preview both routes.</p>}
                  {!unit && <p className="detail">Dispatch is unavailable until an eligible simulated ambulance is available.</p>}
                  {unit && hospital && !preview && !loadingRoute && <p className="detail">Route preview unavailable. Retry recommendations to try again.</p>}
                  <button type="button" className="primary wide confirm-route" disabled={working || !unit || !hospital || !preview || loadingRoute}
                    onClick={dispatch}><Ambulance size={16}/>Confirm Ambulance &amp; Hospital Allocation</button>
                </div>}
              </>}
              <div className="card-head compact"><h2>Active dispatches</h2><span className="count">{active.length}</span></div>
              {active.length ? active.map(m=><button key={m.id} className="dispatch-row" onClick={()=>openMission(m)}>
                <span><strong>{m.location}</strong><small>{m.id} · {m.unit.id}</small></span><span className="dispatch-status"><b className={'severity '+severityClass(m.severity)}>{m.severity ?? "Unspecified"}</b>{m.status}</span><ArrowRight size={16}/></button>)
                :<div className="empty">{canDispatch ? "No active dispatches. Create an incident to start." : "No active dispatches."}</div>}
            </section>
            <section className="card side-panel" ref={reviewPanel} tabIndex={-1}>
              <div className="card-head"><div><h2>{mission?(isActive(mission)?'Track ambulance':'Dispatch record'):canDispatch?(linkedReport?'Review public report':'Incident intake'):isCrew?'Assigned unit':'Operations summary'}</h2><p>{mission?mission.id:canDispatch?(linkedReport?'Review submitted details and simulated recommendations':'Enter the details for a simulated call'):isCrew?user.unit_id:'Dispatch and capacity at a glance'}</p></div>
                <span className="icon teal">{mission?<Navigation size={19}/>:<Siren size={19}/>}</span></div>
              {canDispatch && !mission && !requestId && !linkedReport && <div className="operator-address" ref={addressRef}>
                <h3>Accident address</h3>
                <PlaceSearch key={addressRevision} incident autocomplete={data?.address_autocomplete} selected={place}
                  onSelect={selectPlace} onClear={()=>selectPlace(null)} onError={handleError}/>
                <button type="button" className="secondary" onClick={detectLocation}>Use My Current Location</button>
                {deviceMessage && <p role="status" className="detail">{deviceMessage}</p>}
                {device && <div className="patient-fields">
                  <strong>Is this the accident location?</strong>
                  <p className="detail">{device.label ? device.label+' · Approximate address' : 'Detected device coordinates'}</p>
                  <p className="detail">{device.point.map(n=>n.toFixed(5)).join(', ')}
                    {Number.isFinite(device.accuracy) && device.accuracy>0 && ' · Accuracy ±'+Math.ceil(device.accuracy)+' m'}</p>
                  <button className="secondary" type="button" disabled={device.resolving} onClick={()=>selectPlace({point:device.point,
                    label:device.label,source:'device',kind:'Approximate device location'})}>Confirm as accident location</button>
                  <button className="link-button" type="button" onClick={clearDevice}>Dismiss</button>
                </div>}
              </div>}
              {mission ? <div className="panel-body">
                <div className="mission-title"><h3>{mission.location}</h3><b className={'severity '+severityClass(mission.severity)}>{mission.severity ?? "Unspecified"}</b></div>
                <p className="detail">{mission.status} · Simulated traffic {mission.traffic}</p>
                {mission.scene_point && <p className="detail">SIMULATED position · {mission.position.map(n=>n.toFixed(5)).join(", ")}</p>}
                {mission.leg.source==='Simulation fallback' && <p className="detail">Road routing unavailable · schematic straight-line movement.</p>}
                {mission.unit.temporary && <p className="detail">Temporary simulated ambulance · {mission.unit.driver} · simulation only</p>}
                {isActive(mission) && <p className="detail">{mission.leg.km.toFixed(2)} km remaining · ETA {mission.leg.eta} min · {mission.leg.source}</p>}
                {mission.route_decision && <p className="detail">{mission.route_decision}</p>}
                {(mission.patient?.name || mission.patient?.contact || mission.notes) && <div className="patient-summary">
                  {mission.patient?.name && <strong>{mission.patient.name}</strong>}
                  {mission.patient?.contact && <small>{mission.patient.contact}</small>}
                  {mission.notes && <p>{mission.notes}</p>}
                </div>}
                <div className="assignment"><strong>{mission.unit.id}</strong><small>{mission.unit.type}</small><strong>{mission.hospital.name}</strong><small>{mission.hospital.point ? 'Real map destination · Emergency availability unverified' : mission.hospital.facilities.join(' · ')}</small></div>
                {mission.status==='Pending acceptance' && <div className="patient-fields"><strong>Assignment pending acceptance</strong><p className="detail">The simulated ambulance is reserved and stationary until assigned personnel accepts.</p>{isCrew && <button type="button" className="primary wide" disabled={working} onClick={()=>update('accept')}>Accept assignment</button>}{canDispatch && <button type="button" className="secondary" disabled={working} onClick={()=>update('cancel')}>Cancel assignment</button>}</div>}
                {mission.crew_controlled && <div className="patient-fields"><p className="detail">Pickup ETA: {mission.unit.leg.eta} min · Hospital ETA: {mission.hospital.leg.eta} min · Simulated</p>{mission.description && <p>{mission.description}</p>}{mission.observations && <p className="detail">{Object.entries(mission.observations).map(([k,v])=>k.replaceAll('_',' ')+': '+(v===true?'Yes':v===false?'No':'Unknown')).join(' · ')}</p>}
                {mission.status==='Accepted' && <><strong>Accepted · stationary</strong>{isCrew && <button type="button" className="primary wide" disabled={working} onClick={()=>update('start')}>Start Journey</button>}</>}
                {isCrew && ['En route to scene','En route to hospital'].includes(mission.status) && <button type="button" className="secondary wide" onClick={()=>setPlaying(!playing)}>{playing?'Pause simulated movement':'Resume simulated movement'}</button>}
                {mission.status==='At pickup' && <><p role="status">Pickup location reached · awaiting personnel confirmation. Movement stopped.</p>{isCrew && <button type="button" className="primary wide" disabled={working} onClick={()=>update('confirm_pickup')}>Confirm Pickup</button>}</>}{mission.status==='Pickup Confirmed' && <><p role="status">Pickup Confirmed · simulated ambulance remains stationary.</p>{isCrew && <button type="button" className="primary wide" disabled={working} onClick={()=>update('start_hospital')}>Start Hospital Journey</button>}</>}
                {mission.status==='At hospital' && <><p role="status">Simulated hospital reached · awaiting arrival confirmation.</p>{isCrew && <button type="button" className="primary wide" disabled={working} onClick={()=>update('confirm_arrival')}>Confirm Arrival</button>}</>}
                {mission.status==='Arrival Confirmed' && <><p role="status">Arrival Confirmed · mission remains assigned.</p>{isCrew && <button type="button" className="primary wide" disabled={working} onClick={()=>update('complete')}>Complete Mission</button>}</>}</div>}
                {canDispatch && isActive(mission) && mission.crew_controlled && mission.status!=='Pending acceptance' && <button type="button" className="secondary" disabled={working} onClick={()=>update('cancel')}>Cancel assignment</button>}
                {canDispatch && isActive(mission) && !mission.crew_controlled && mission.status!=='Pending acceptance' && <>
                  {mission.scene_point && <button className="primary wide" type="button" onClick={()=>setPlaying(!playing)}>
                    <Navigation size={16}/>{playing?'Pause simulated movement':'Play simulated movement'}</button>}
                  <button disabled={working} className={mission.scene_point?"secondary wide":"primary wide"} onClick={()=>update('advance')}><Navigation size={16}/>Advance simulation</button>
                  <label className="field">Traffic update<select value={traffic} onChange={e=>setTraffic(e.target.value)}>{trafficLevels.filter(t=>!mission.scene_point || t!=="Road closure").map(t=><option key={t}>{t}</option>)}</select></label>
                  <button disabled={working} className="secondary wide" onClick={()=>update('reroute')}><Route size={16}/>{mission.scene_point?"Recalculate with simulated traffic":"Recalculate route"}</button>
                  <button disabled={working} className="text-button" onClick={()=>update('cancel')}>Cancel dispatch</button>
                </>}
                {canDispatch && isActive(mission) && (patientDraft ? <form className="patient-fields" onSubmit={event=>{
                  event.preventDefault();
                  run(async()=>{
                    await api('/missions/'+mission.id+'/patient','PUT',patientDraft);
                    setPatientDraft(null);
                    await refresh();
                  },'Patient details updated.');
                }}>
                  <PatientFields details={patientDraft} onChange={(key,value)=>setPatientDraft({...patientDraft,[key]:value})}/>
                  <div className="page-actions">
                    <button className="primary" disabled={working}>Save patient details</button>
                    <button className="secondary" type="button" onClick={()=>setPatientDraft(null)}>Close</button>
                  </div>
                </form>:<button className="secondary edit-patient" onClick={()=>setPatientDraft({
                  patient_name:mission.patient?.name ?? '',patient_contact:mission.patient?.contact ?? '',notes:mission.notes ?? ''
                })}>Edit patient details</button>)}
                {mission.severity_review && <p className="detail" role="status">Review the current assignment against the updated severity. The ambulance and destination are unchanged.</p>}
                {canDispatch && isActive(mission) && <form className="patient-fields" onSubmit={event=>{
                  event.preventDefault();
                  if (!severityDraft) return;
                  run(async()=>{
                    await api('/missions/'+mission.id+'/severity','PATCH',severityDraft);
                    setSeverityDraft(null);
                    await refresh();
                  },'Severity override recorded.');
                }}>
                  <SeverityFields value={severityDraft} onChange={setSeverityDraft}/>
                  <button className="secondary" disabled={working || !severityDraft || severityDraft.level===mission.severity}>Save severity override</button>
                </form>}
                <DestinationChange key={mission.id} mission={mission} crew={isCrew} canDispatch={canDispatch}
                  run={run} refresh={refresh} working={working}/>
                {!isCrew && <MissionRecords mission={mission} onRoute={setArchivedRoute}/>}
                {archivedRoute && <button className="link-button" type="button" onClick={()=>setArchivedRoute(null)}>Hide recorded route</button>}
                <h3>Activity log</h3>
                <ol className="timeline">{[...mission.events].reverse().map((e,i)=><li key={i}>{e.message}<small>{new Date(e.time).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'})}</small></li>)}</ol>
              </div> : canDispatch ? <form className="panel-body" onSubmit={evaluate}>
                {requestId && <p className="detail">Saved emergency request · {requestId}</p>}{linkedReport ?
                  <div className="patient-fields"><strong>Public report {linkedReport.id}</strong>
                    <p>{linkedReport.location_label || "Not provided"}</p>
                    <p className="detail">Location accuracy: {linkedReport.location_quality || "Not provided"}</p><p className="detail">Submitted: {new Date(linkedReport.created_at).toLocaleString()}</p>
                    <p className="detail">Reported pin · {linkedReport.point.join(', ')}.</p>
                    <dl className="report-detail-list"><div><dt>Required assistance</dt><dd>{linkedReport.assistance || 'Not provided'}</dd></div>
                    <div><dt>Emergency description / notes</dt><dd className="plain-text">{linkedReport.description || 'Not provided'}</dd></div>
                    <div><dt>Contact</dt><dd>{linkedReport.contact || 'Not provided'}</dd></div>
                    {Object.entries({alert:'Patient alert',breathing_issue:'Breathing difficulty',bleeding:'Heavy bleeding',mobility:'Can move independently'}).map(([key,label])=><div key={key}><dt>{label}</dt><dd>{linkedReport.patient_condition?.[key] == null?'Not provided':linkedReport.patient_condition[key]?'Yes':'No'}</dd></div>)}</dl>
                    {Object.values(linkedReport.patient_condition ?? {}).filter(value=>value!==null).length<4 && <p className="detail">Condition not fully reported. Unreported observations remain Unknown; review before requesting an academic prediction.</p>}
                     {linkedReport.has_photo && <div className="patient-fields"><strong>Report attachments (simulation)</strong><div className="page-actions">
                      {Array.from({length:linkedReport.photo_count ?? 1},(_,index)=>{
                        const source='/api/public/queue/'+linkedReport.id+'/photo?index='+index;
                        return <a key={index} href={source} target="_blank" rel="noreferrer"><img src={source} alt={'Submitted attachment '+(index+1)} loading="lazy" style={{maxWidth:'100%',maxHeight:240,objectFit:'contain'}}/></a>;
                      })}
                    </div></div>}
                    <button type="button" className="secondary" onClick={()=>run(()=>navigator.clipboard.writeText(linkedReport.id),'Tracking ID copied.')}>Copy Tracking ID</button>
                    {linkedReport.confirmed_extraction && <div className="patient-fields"><strong>User-confirmed AI summary</strong><p>{linkedReport.confirmed_extraction.summary}</p><p className="detail">Reported category: {linkedReport.confirmed_extraction.category || 'Unknown'}</p>{['keywords','injuries','symptoms','body_areas'].map(key=><p key={key} className="detail">{key.replaceAll('_',' ')}: {linkedReport.confirmed_extraction[key]?.length?linkedReport.confirmed_extraction[key].map(f=>f.text+' ('+f.status+')').join(', '):'Unknown'}</p>)}<p className="detail">Missing or uncertain: {linkedReport.confirmed_extraction.missing_or_uncertain?.join(', ') || 'Unknown'}</p><p className="detail">Reported observations are user-reviewed, not medically verified.</p></div>}
                    {linkedReport.corrected_point && <p className="detail">Reviewed coordinates · {linkedReport.corrected_point.join(', ')}</p>}
                    <button type="button" className="secondary" onClick={()=>setChoosingPin(!choosingPin)} aria-pressed={choosingPin}>Correct map pin</button>
                    {choosingPin && <p className="detail">Click the corrected location on the map.</p>}
                    <details className="report-corrections"><summary>Request correction or reject report</summary><p className="detail">Enter a reason to enable these actions. Select a corrected pin to save a location correction.</p><label className="field">Review reason<input value={reviewReason} maxLength={400} onChange={e=>setReviewReason(e.target.value)}/></label>
                    <div className="page-actions">
                      {correction && <button type="button" className="secondary" disabled={working || !reviewReason.trim()}
                        onClick={()=>reviewReport(linkedReport,'correct_location')}>Confirm corrected pin {correction.map(n=>n.toFixed(5)).join(', ')}</button>}
                      <button type="button" className="secondary" disabled={working || !reviewReason.trim()} onClick={()=>reviewReport(linkedReport,'request_correction')}>Request correction</button>
                      <button type="button" className="secondary" disabled={working || !reviewReason.trim()} onClick={()=>reviewReport(linkedReport,'reject')}>Reject report</button>
                    </div></details></div> : null}
                {!requestId && !linkedReport && <div className="page-actions pin-tools">
                  <button type="button" className="secondary" aria-pressed={choosingPin} onClick={()=>setChoosingPin(!choosingPin)}>
                    {choosingPin?'Cancel pin selection':'Choose map pin'}</button>
                  {choosingPin && <small role="status">Click a location on the India street map.</small>}
                  {form.point && <small>{form.point.map(value=>value.toFixed(5)).join(', ')} · Confirmed incident coordinates</small>}
                </div>}
                <label className="field">Emergency type<select value={form.category} onChange={e=>change('category',e.target.value)}>
                  {['Medical emergency','Road accident','Other'].map(x=><option key={x}>{x}</option>)}
                </select></label>
                <fieldset className="operator-conditions"><legend>Reported patient condition</legend>
                  {[['alert','Patient is alert'],['breathing_issue','Breathing difficulty'],['bleeding','Heavy bleeding'],['mobility','Can move independently']].map(([k,name])=>
                    <label className="field" key={k}>{name}<select value={form[k]===true?"yes":form[k]===false?"no":"unknown"} onChange={e=>change(k,e.target.value==="unknown"?null:e.target.value==="yes")}><option value="unknown">Unknown</option><option value="yes">Yes</option><option value="no">No</option></select></label>)}
                </fieldset>
                <label className="check"><input type="checkbox" checked={form.observations_reviewed && observationsKnown(form)} disabled={!observationsKnown(form)} onChange={e=>change('observations_reviewed',e.target.checked)}/> I have reviewed all four observations for academic simulation.</label>
                {(!observationsKnown(form) || !form.observations_reviewed) && <p className="detail" role="status">Prediction Unavailable. Confirm all four known observations to enable the academic model. You may still choose simulated resources manually.</p>}
                {incidentPoint && <>
                  {searchingArea && <p role="status" className="detail">Looking up nearby mapped hospitals…</p>}
                  {area?.warning && <p className="detail">Nearby hospital data is temporarily unavailable. Analyze incident to retry.</p>}
                  {area?.temporary_authorized && !area.fleet_configured && <label className="check">
                    <input type="checkbox" checked={form.temporary_fleet} onChange={event=>change('temporary_fleet',event.target.checked)}/>
                    Use Admin-authorized temporary simulated fleet</label>}
                  {area && !area.fleet_configured && !area.temporary_authorized && !area.warning &&
                    <p className="detail">No simulated fleet covers this location. An Admin can open Ambulance fleet and authorize temporary demo units at this address.</p>}
                </>}
                {!linkedReport && <button type="submit" disabled={working || analyzing || !data} className="primary wide"><Activity size={16}/>{analyzing?"Analyzing incident…":"Analyze incident"}<ArrowRight size={16}/></button>}
                <details className="patient-fields"><summary>Traffic, incident notes and severity override</summary>
                <label className="field">Traffic conditions<select value={form.traffic} onChange={e=>change('traffic',e.target.value)}>
                  {trafficLevels.filter(x=>!incidentPoint || x!=="Road closure").map(x=><option key={x}>{x}</option>)}
                </select></label>
                <label className="field">Emergency description<textarea rows={2} maxLength={500}
                  value={form.description} onChange={event=>setForm(old=>({...old,description:event.target.value}))}/></label>
                <SeverityFields optional value={form.severity_override} onChange={value=>change('severity_override',value)}/>

                </details>
                <details className="patient-fields"><summary>Patient details (optional)</summary>
                  <PatientFields details={form} onChange={change}/>
                </details>
                {!requestId && <button className="secondary wide" type="button" disabled={working} onClick={saveRequest}>{working?'Saving / updating…':'Save emergency request'}</button>}
                {linkedReport && <><button type="button" className="primary wide" disabled={working || analyzing} onClick={()=>{
                  if (form.severity_override && form.severity_override.reason.trim().length<3) {
                    setError('Enter an override reason of at least three characters.');
                    return;
                  }
                  if (observationsKnown(form) && !form.observations_reviewed) change('observations_reviewed',true);
                  else if (!plan || !plan.units.length || !plan.hospitals.length) analyze(incidentPayload());
                  document.getElementById('dispatch-recommendation-start')?.scrollIntoView({block:'start',behavior:'smooth'});
                }}><Activity size={16}/>{analyzing?'Preparing recommendations…':observationsKnown(form)?'Confirm Review & View Recommendations':'View Recommendations (manual)'}<ArrowRight size={16}/></button>
                <p className="detail">Select an ambulance and hospital in the recommendations, then confirm allocation after reviewing the route preview.</p></>}
                {plan && plan.mode!=='geographic' && <div className="recommendation">
                  <div className="mission-title"><h3>Recommended dispatch</h3><b className={'severity '+severityClass(plan.severity)}>{plan.severity ?? "Unspecified"}</b></div>
                  <p className="detail">Academic simulation prediction: {plan.predicted_severity ?? "Prediction Unavailable"}{plan.severity && plan.predicted_severity!==plan.severity ? " · Operator-selected simulated severity: "+plan.severity : ""}</p>{plan.predicted_severity && <PatternSummary plan={plan}/>}
                  <small>Required facilities · {plan.required.join(', ')}</small>
                  {plan.units.length > 0 && plan.hospitals.length > 0 ? <>
                    <label className="field">Select Ambulance<select aria-label="Select Ambulance" value={unitId} onChange={e=>setUnit(e.target.value)}>
                      <option value="">Select an ambulance</option>{plan.units.map(u=><option key={u.id} value={u.id}>{u.id} · {u.leg.eta} min · {u.leg.km.toFixed(1)} km</option>)}
                    </select></label>
                    <label className="field">Select Hospital<select aria-label="Select Hospital" value={hospitalId} onChange={e=>setHospital(e.target.value)}>
                      <option value="">Select a hospital</option>{plan.hospitals.map(h=><option key={h.id} value={h.id}>{h.name} · {h.leg.eta} min</option>)}
                    </select></label>
                    <small>{hospital?.beds} available beds · {hospital?.leg.km.toFixed(1)} km to hospital</small>
                    <button type="button" disabled={working || !unit || !hospital} className="secondary wide" onClick={dispatch}><Ambulance size={16}/>Confirm dispatch</button>
                  </>:<p>No eligible {plan.units.length===0?'ambulance':'hospital'} available.</p>}
                </div>}
              </form> : <div className="panel-body">
                <dl className="shift-summary">
                  {isCrew ? <div><dt>Unit status</dt><dd>{data ? (units[0]?.available ? 'Available' : 'On dispatch') : '—'}</dd></div> : <>
                  <div><dt>En route to scene</dt><dd>{active.filter(m=>m.status==='En route to scene').length}</dd></div>
                  <div><dt>En route to hospital</dt><dd>{active.filter(m=>m.status==='En route to hospital').length}</dd></div>
                  <div><dt>Completed dispatches</dt><dd>{missions.filter(m=>m.status==='Completed').length}</dd></div>
                  <div><dt>Available beds</dt><dd>{hospitals.reduce((sum,h)=>sum+h.beds,0)}</dd></div></>}
                </dl>
                <p>Select an active dispatch to view its route and activity log.</p>
              </div>}
            </section>
          </div>
        </>}
        {tab==='Ambulance fleet' && data && <>
          {canManage && city!=='geographic' && <button className="secondary" onClick={()=>changeCity('geographic')}>Configure a base anywhere in India</button>}
          {canManage && city==='geographic' && mapData && <section className="card map-card geographic-directory">
            <div className="card-head"><div><h2>Simulated ambulance base</h2><p>Find a public location or select a map pin. Use Add unit and Save to store the base.</p></div></div>
            <PlaceSearch selected={fleetBase} onSelect={setFleetBase} onClear={()=>setFleetBase(null)} onError={handleError}/>
            {fleetBase && <div className="panel-body">
              {confirmArea ? <><p>Authorize temporary simulated dispatch near this location for eight hours?</p>
                <button className="primary" type="button" disabled={working} onClick={()=>run(async()=>{
                  await api('/geography/temporary-areas','POST',{point:fleetBase.point});
                  setConfirmArea(false);
                },'Temporary fleet authorized.')}>Confirm temporary authorization</button>
                <button type="button" className="secondary" onClick={()=>setConfirmArea(false)}>Cancel authorization</button></> :
                <button className="secondary" type="button" onClick={()=>setConfirmArea(true)}>Authorize a temporary simulated fleet here</button>}
            </div>}
            <RoadMap data={mapData} place={fleetBase} choosingPin onPin={({lat,lng})=>{
              if (lat>=6.5 && lat<=37.5 && lng>=68 && lng<=97.5) setFleetBase({point:[lat,lng],label:'Selected map base',source:'OpenStreetMap'});
            }}/>
          </section>}
          <Inventory key={city+":units"} kind="units" city={city} records={units} nodes={graph?.nodes ?? {}}
            coordinateBase={city==='geographic'?fleetBase:null} canManage={canManage} refresh={refresh} run={run} working={working}/>
        </>}
        {tab==='Hospitals' && data && <>
          <HospitalDirectory key={city} cities={cities} city={city} initialPlace={incidentPoint ? place : null}
            mapData={mapData} onError={handleError} renderMap={(records,selected,select)=>
              <RoadMap data={{...mapData,units:[],hospitals:[],sites:{},edges:[]}} place={selected}
                realHospitals={records} choosingPin onPin={({lat,lng})=>{
                  if (lat>=6.5 && lat<=37.5 && lng>=68 && lng<=97.5) select({point:[lat,lng],label:'Selected map area',source:'OpenStreetMap'});
                }}/>}
          />
          <details className="card panel-body"><summary>Simulated hospital inventory</summary>
            <Inventory key={city+":hospitals"} kind="hospitals" city={city} records={hospitals} nodes={graph?.nodes ?? {}}
              canManage={canManage} refresh={refresh} run={run} working={working}/>
          </details>
        </>}
        {tab==='Analytics and reports' && canManage && <Reports key={refreshIndex} onError={handleError}/>}
        {tab==='Public Reports' && canDispatch && <PublicQueue reports={publicReports} cities={cities} working={working} review={reviewReport} open={prepareReport}/>}
        {tab==='Help Center' && <HelpCenter key={refreshIndex} admin={canManage} onError={handleError} run={run} working={working} openAssistant={()=>setAssistantOpen(true)}/>}
        {tab==='Notifications' && <Notifications events={events} reload={refreshNotifications} run={run} working={working} openIncident={id=>run(async()=>{
          const latest = await refresh();
          const selected = latest.missions.find(m=>m.id===id);
          if (selected) openMission(selected);
          else throw new Error('This dispatch is unavailable.');
        })}/>}
        {tab==='User Management' && canManage && <>
          <Profile key={refreshIndex} approvalsOnly afterDecision={()=>setAuditIndex(index=>index+1)} user={user} units={data?.units ?? []} run={run} working={working} onError={handleError}/>
          <StaffIdentityPanel registry manage={isSuper}/>
          {isSuper && <AdminPermissions key={refreshIndex + ":" + auditIndex} run={run} working={working} onError={handleError} username={user.username} onSignedOut={onSignedOut}/>}
        </>}
        {tab==='Profile and settings' && <Profile key={refreshIndex} user={user} roleName={roleName} units={units} run={run} working={working} onError={handleError} onSignedOut={onSignedOut}/>}
        {tab==='Incident history' && <Table headers={['Incident','City','Location','Severity','Status','']} rows={[
          ...(data?.requests ?? []).map(item=>[item.id,cities[item.city]?.name ?? item.city,item.location,item.severity,item.status,
            canDispatch ? <button className="secondary" onClick={()=>resumeRequest(item)}>Resume request</button> : '']),
          ...missions.map(m=>[m.id,cities[m.city]?.name ?? m.city,m.location,m.severity,m.status,
            <button className="secondary" onClick={()=>openMission(m)}>View dispatch</button>])
        ]}/>}
        {isCrew && tab==='Incident history' && mission && !isActive(mission) && <section className="card panel-body">
          <h2>Dispatch record</h2><p>{mission.id} · {mission.location} · {mission.status}</p>
          <p>{mission.unit.id} · {mission.hospital.name}</p>
          <DestinationHistory mission={mission}/>
        </section>}
        {tab==='Model evaluation' && data && <><div className="stats evaluation">
          <Stat icon={Activity} label="Severity accuracy" value={(100*data.metrics.severity_accuracy).toFixed(1)+'%'} color="teal"/>
          <Stat icon={Clock3} label="ETA mean absolute error" value={data.metrics.eta_mae_minutes+' min'} color="blue"/>
          <Stat icon={Cross} label="Held-out records" value={data.metrics.test_rows} color="purple"/></div>
          <section className="card panel-body"><h2>Synthetic model evaluation</h2><p>Two random forests were trained with {data.metrics.training_rows} synthetic records. Accuracy measures agreement with generated severity labels. Mean absolute error compares predicted and generated travel times on held-out synthetic records.</p></section></>}
        {tab===overview && <section className="card activity-feed">
          <div className="card-head"><div><h2>Incident activity</h2><p>Recent simulation updates · {graph?.name ?? 'workspace'}</p></div></div>
          {activity.filter(event=>event.city===city).slice(0,8).map(event=><button className="dispatch-row" key={event.id}
            onClick={()=>{const target=missions.find(m=>m.id===event.mission_id);if(target)openMission(target);}}>
            <span><strong>{event.message}</strong><small>{event.location} · {event.mission_id}</small></span>
            <time dateTime={event.time}>{new Date(event.time).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}</time>
          </button>)}
          {!activity.some(event=>event.city===city) && <p className="empty">No incident updates yet.</p>}
        </section>}
      </div>
    </main>
  </div>;
}

function Stat({icon:Icon,label,value,color}) {
  return <div className="card stat"><span className={'icon '+color}><Icon size={19}/></span><div><small>{label}</small><strong>{value}</strong></div></div>;
}

function Table({headers,rows}) {
  return <section className="card table-wrap">{rows.length?<table>
    <thead><tr>{headers.map((h,i)=><th key={i} scope="col">{h}</th>)}</tr></thead>
    <tbody>{rows.map((row,i)=><tr key={i}>{row.map((cell,j)=><td key={j}>{cell}</td>)}</tr>)}</tbody>
  </table>:<div className="empty">No records to display.</div>}</section>;
}

createRoot(document.getElementById('root')).render(<Session Dashboard={App} Portal={PublicPortal}/>);
