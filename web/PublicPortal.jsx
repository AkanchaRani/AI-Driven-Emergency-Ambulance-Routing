import {RecoveryForm} from './AccountRecovery';
import React, {useEffect, useRef, useState} from 'react';

import {ArrowRight, LocateFixed, Phone, Mic, Square, Camera, Images, ChevronDown, ShieldCheck, CheckCircle2, Copy} from 'lucide-react';
import {api, Brand} from './Auth';
import {Assistant} from './Help';
import {PublicPlaceLookup, PublicReportMap} from './PublicReportMap';
import {PublicTrackingMap} from './PublicTrackingMap';
import './PublicPortalTheme.css';

const india = {center:[22.8,79],zoom:5,nodes:{},edges:[],sites:{}};
const accuracyNote = accuracy=>Number.isFinite(accuracy) && accuracy>0 ? " Accuracy ±"+Math.ceil(accuracy)+" m." : "";
const inRegion = ([lat,lon])=>lat>=6.5 && lat<=37.5 && lon>=68 && lon<=97.5;
const assistance = ['Medical assistance','Road accident response','Other assistance'];
export const reportCategory = {'Medical assistance':'Medical emergency','Road accident response':'Road accident','Other assistance':'Other'};

function TrackingStatus({report}) {
  return <div className="public-status">
    <div><strong>{report.id}</strong><small>{report.city} · {new Date(report.created_at).toLocaleString()}</small></div>
    <span className="tag">{report.status}</span>{report.reason && <small>{report.reason}</small>}
  </div>;
}

const privateCodePattern = /^(?:REP-[A-F0-9]{16}|PR-[2-9A-HJ-NP-Z]{6})\.[a-f0-9]{64}$/;
const linkCode = () => {
  const code = window.location.hash.slice(1);
  return privateCodePattern.test(code) ? code : '';
};

function uploadReport(payload, progress) {
  return new Promise((resolve,reject)=>{
    const request = new XMLHttpRequest();
    request.open('POST','/api/public/reports');
    request.setRequestHeader('Content-Type','application/json');
    request.responseType = 'json';
    request.timeout = 65000;
    request.upload.onprogress = event => {
      if(event.lengthComputable) progress(Math.round(100*event.loaded/event.total));
    };
    request.onerror = request.ontimeout = ()=>reject(new Error('Upload interrupted. Retry to use the same tracking credential.'));
    request.onload = ()=>{
      if(request.status>=200 && request.status<300 && request.response?.id) return resolve(request.response);
      reject(new Error(typeof request.response?.detail==='string' ? request.response.detail :
        request.status===413 ? 'The report exceeds the upload limit.' : 'Report upload failed. Check your attachments and try again.'));
    };
    request.send(JSON.stringify(payload));
  });
}

function token() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), byte=>byte.toString(16).padStart(2,'0')).join('');
}

export function PublicPortal({user, staffSignedIn, onSignOut, sessionError, sessionNotice, view="report", onNavigate}) {
  const [assistantOpen,setAssistantOpen] = useState(false);
  const [description,setDescription]=useState('');
  const [photos,setPhotos]=useState([]);
  const [uploadProgress,setUploadProgress]=useState(null);
  const replacePhotoIndex=useRef(null);
  const processingPhotos=useRef(false);
  const [photoNote,setPhotoNote]=useState('');
  const [photoLoading,setPhotoLoading]=useState(false);
  const photoGeneration=useRef(0);
  const galleryInput=useRef(null);
  const cameraStream=useRef(null);
  const cameraGeneration=useRef(0);
  const cameraVideo=useRef(null);
  const [cameraOpen,setCameraOpen]=useState(false);
  const [cameraReady,setCameraReady]=useState(false);
  function closeCamera(){
    cameraGeneration.current++;
    cameraStream.current?.getTracks().forEach(track=>track.stop());
    cameraStream.current=null;
    setCameraOpen(false);setCameraReady(false);
  }
  useEffect(()=>()=>{cameraGeneration.current++;cameraStream.current?.getTracks().forEach(track=>track.stop());},[]);
  async function openCamera(){
    closeCamera();setPhotoNote('');
    if(!navigator.mediaDevices?.getUserMedia){setPhotoNote('Camera access requires HTTPS or localhost. You can still choose a file.');return;}
    const generation=++cameraGeneration.current;
    setCameraOpen(true);
    try{
      const stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false});
      if(generation!==cameraGeneration.current){stream.getTracks().forEach(track=>track.stop());return;}
      cameraStream.current=stream;
      if(cameraVideo.current){cameraVideo.current.srcObject=stream;await cameraVideo.current.play();}
      if(generation===cameraGeneration.current)setCameraReady(true);
    }catch(err){if(generation===cameraGeneration.current){closeCamera();setPhotoNote(err.name==='NotAllowedError'?'Camera permission denied. Allow camera access in the browser or choose a file.':'Camera unavailable. Check whether another application is using it, or choose a file.');}}
  }
  async function captureCamera(){
    const video=cameraVideo.current;
    if(!video?.videoWidth || !video.videoHeight || processingPhotos.current || photos.length>=5)return;
    const canvas=document.createElement('canvas');
    const ratio=Math.min(1,1600/Math.max(video.videoWidth,video.videoHeight));
    canvas.width=Math.round(video.videoWidth*ratio);canvas.height=Math.round(video.videoHeight*ratio);
    canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.85));
    if(blob)await addPhotos([new File([blob],'camera-photo.jpg',{type:'image/jpeg'})]);
    else setPhotoNote('Unable to capture photo. Try again or choose a file.');
  }

  async function choosePhoto(event){
    const files=Array.from(event.target.files || []);
    event.target.value='';
    if(!files.length)return;
    closeCamera();
    await addPhotos(files,replacePhotoIndex.current);
  }

  async function addPhotos(files, replacement=null){
    if(processingPhotos.current)return;
    if(files.length > (replacement===null ? 5-photos.length : 1)){
      setPhotoNote(replacement===null?'You can attach up to five images.':'Choose one replacement image.');
      return;
    }
    processingPhotos.current=true;
    const generation=++photoGeneration.current;
    setPhotoLoading(true);
    setPhotoNote('');
    const accepted=[];
    const errors=[];
    try{
      for(const [index,file] of files.entries()){
        try{
          if(!['image/jpeg','image/png','image/webp'].includes(file.type) || file.size>15*1024*1024){
            throw Error('Choose a JPEG, PNG or WebP image up to 15 MB.');
          }
          const bitmap=await createImageBitmap(file);
          try{
            const canvas=document.createElement('canvas');
            const context=canvas.getContext('2d');
            if(!context)throw Error('Image processing is unavailable.');
            let preview;
            for(const [dimension,quality] of [[1600,.82],[1200,.70],[800,.62],[640,.50]]){
              const scale=Math.min(1,dimension/Math.max(bitmap.width,bitmap.height));
              canvas.width=Math.max(1,Math.round(bitmap.width*scale));
              canvas.height=Math.max(1,Math.round(bitmap.height*scale));
              context.fillStyle='#fff';
              context.fillRect(0,0,canvas.width,canvas.height);
              context.drawImage(bitmap,0,0,canvas.width,canvas.height);
              preview=canvas.toDataURL('image/jpeg',quality);
              if(preview.split(',')[1]?.length<=262144)break;
            }
            const encoded=preview?.split(',')[1];
            if(!encoded || encoded.length>262144)throw Error('Image could not be compressed to the upload limit.');
            accepted.push({preview,encoded});
          }finally{bitmap.close();}
        }catch(error){errors.push('Image '+(index+1)+': '+(error.message || 'Unable to read this image.'));}
      }
      if(generation===photoGeneration.current){
        setPhotos(current=>replacement===null?[...current,...accepted]:
          current.map((image,index)=>index===replacement && accepted.length?accepted[0]:image));
        setPhotoNote(errors.join(' '));
      }
    }finally{
      processingPhotos.current=false;
      if(generation===photoGeneration.current)setPhotoLoading(false);
    }
  }
  function clearPhotos(){closeCamera();photoGeneration.current++;setPhotos([]);setPhotoLoading(false);setPhotoNote('');}

  const [observations,setObservations]=useState({});
  const [suggestion,setSuggestion]=useState(null);
  const [confirmed,setConfirmed]=useState(null);
  const [extracting,setExtracting]=useState(false);
  const [extractNote,setExtractNote]=useState('');
  const extractionRequest=useRef(null);
  useEffect(()=>{extractionRequest.current?.abort();setExtracting(false);setSuggestion(null);setConfirmed(null);setExtractNote('');},[description]);
  useEffect(()=>()=>extractionRequest.current?.abort(),[]);
  async function extract(){
    const controller=new AbortController();extractionRequest.current=controller;setExtracting(true);setExtractNote('');setSuggestion(null);
    try{
      const r=await api('/public/extract','POST',{description,fictional_confirmation:true},AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]));
      if(!controller.signal.aborted){if(r.available)setSuggestion(r);else setExtractNote(r.reason);}
    }catch{if(!controller.signal.aborted)setExtractNote('AI extraction unavailable. Continue manually.');}
    finally{if(!controller.signal.aborted)setExtracting(false);}
  }

  const [speechLanguage,setSpeechLanguage]=useState('en-IN');
  const [recording,setRecording]=useState(false);
  const [speechNote,setSpeechNote]=useState('');
  const recognition=useRef(null);
  function stopSpeech(){
    const active=recognition.current;
    recognition.current=null;
    if(active){active.onresult=null;active.onerror=null;active.onend=null;try{active.abort();}catch{}}
    setRecording(false);
  }
  useEffect(()=>()=>{const active=recognition.current;recognition.current=null;if(active){active.onresult=null;active.onerror=null;active.onend=null;try{active.abort();}catch{}}},[]);
  function startSpeech(){
    const Speech=window.SpeechRecognition || window.webkitSpeechRecognition;
    if(!Speech){setSpeechNote('Speech recognition is not supported in this browser. You can type your description.');return;}
    if(recognition.current)return;
    const active=new Speech();
    recognition.current=active;
    active.lang=speechLanguage;active.continuous=true;active.interimResults=false;
    active.onresult=event=>{
      if(recognition.current!==active)return;
      const words=Array.from(event.results).slice(event.resultIndex).filter(result=>result.isFinal).map(result=>result[0].transcript).join(' ').trim();
      if(words)setDescription(previous=>[previous.trim(),words].filter(Boolean).join(' ').slice(0,750));
    };
    active.onerror=event=>{
      if(recognition.current!==active)return;
      recognition.current=null;setRecording(false);
      setSpeechNote(['not-allowed','service-not-allowed'].includes(event.error)?'Microphone permission denied. You can still type.':'Speech recognition unavailable. Retry or type your description.');
    };
    active.onend=()=>{if(recognition.current===active){recognition.current=null;setRecording(false);setSpeechNote('Recording ended. Review and edit the text before submitting.');}};
    try{active.start();setRecording(true);setSpeechNote('Listening...');}
    catch{recognition.current=null;setRecording(false);setSpeechNote('Could not start recording. You can type instead.');}
  }

  const [cities,setCities] = useState(null);
  const [mapConfig,setMapConfig] = useState(null);
  const [city,setCity] = useState('');
  const [point,setPoint] = useState(null);
  const [mappedPlace,setMappedPlace] = useState(null);
  const [pinAccuracy,setPinAccuracy] = useState(null);
  const [landmark,setLandmark] = useState('');
  const [request,setRequest] = useState(null);
  const [tracked,setTracked] = useState(null);
  const [owned,setOwned] = useState([]);
  const [feedback,setFeedback] = useState('');
  const [error,setError] = useState('');
  const [geoNote,setGeoNote] = useState('');
  const [busy,setBusy] = useState(false);
  const [locating,setLocating] = useState(false);
  const [watching,setWatching] = useState(false);
  const [devicePoint,setDevicePoint] = useState(null);
  const [pending,setPending] = useState(null);
  const capture = useRef(null);
  const geoWatch = useRef(null);
  const watchGeneration = useRef(0);
  const [tracking,setTracking] = useState(()=>view==='track'?linkCode():'');
  const [activeCode,setActiveCode] = useState(()=>view==='track'?linkCode():'');
  const [trackingWarning,setTrackingWarning] = useState('');
  const [copyNote,setCopyNote] = useState('');
  const trackForm = useRef(null);
  const retry = useRef(null);
  const graph = cities?.[city] ?? india;
  const needsMap = view==="report" || (view==="track" && Boolean(tracked?.tracking?.ambulance_point));
  useEffect(()=>{
    if (!needsMap || mapConfig) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal,AbortSignal.timeout(65000)]);
    Promise.all([api('/public/cities','GET',undefined,signal),api('/public/map/config','GET',undefined,signal)])
      .then(([graphs,config])=>{setCities(graphs);setMapConfig(config);})
      .catch(()=>{if (!controller.signal.aborted) setError('The map could not load. Refresh to try again.');});
    return ()=>controller.abort();
  },[needsMap,mapConfig]);
  useEffect(()=>{
    return ()=>{
      capture.current?.abort();
      watchGeneration.current+=1;
      if (geoWatch.current!==null) navigator.geolocation.clearWatch(geoWatch.current);
    };
  },[]);
  useEffect(()=>{
    if (!user) return;
    let active = true;
    const refresh = ()=>api('/public/my-reports').then(items=>{if(active)setOwned(items);})
      .catch(err=>{if(active)setFeedback(err.message);});
    refresh();
    const timer = setInterval(()=>{if (!document.hidden) refresh();},8000);
    return ()=>{active=false;clearInterval(timer);};
  },[user]);
  useEffect(()=>{
    if (!activeCode || view!=="track") return;
    const [report_id,tracking_token] = activeCode.split('.');
    let active=true, timer, controller;
    async function refresh(){
      if(!active)return;
      if(!document.hidden){
        controller=new AbortController();
        try{
          const result=await api('/public/track','POST',{report_id,tracking_token},AbortSignal.any([controller.signal,AbortSignal.timeout(10000)]));
          if(!active)return;
          setTracked(result);setTrackingWarning('');
          if(['Completed','Cancelled','Rejected'].includes(result.status))return;
        }catch(err){if(!active)return;setTrackingWarning(err.status===404?'Tracking code no longer available.':'Updates paused; last confirmed simulation position shown. Retrying…');if(err.status===404){setTracked(null);return;}if(err.status===429){timer=setTimeout(refresh,60000);return;}}
      }
      if(active)timer=setTimeout(refresh,12000);
    }
    setTrackingWarning('');refresh();
    return ()=>{active=false;clearTimeout(timer);controller?.abort();};
  },[activeCode,view]);
  function clearCapture() {
    capture.current?.abort(); capture.current=null; setPending(null); setLocating(false); setGeoNote('');
  }
  function pickPoint(value) {
    if (value && !inRegion(value)) {setGeoNote('Choose a pin in the India map region.');return;}
    clearCapture();
    setPoint(value);setMappedPlace(null);setPinAccuracy(null);setLandmark('');setGeoNote('');
  }
  function locate() {
    if (!navigator.geolocation) {setGeoNote('GPS is unavailable. Choose a map pin or landmark.');return;}
    clearCapture();
    const controller=new AbortController(); capture.current=controller;
    setLocating(true);
    setGeoNote('Waiting for location permission…');
    navigator.geolocation.getCurrentPosition(async position=>{
      if(controller.signal.aborted) return;
      const value = [position.coords.latitude,position.coords.longitude];
      if (!inRegion(value)) {setGeoNote('Device location is outside the India map region.');setLocating(false);return;}
      const candidate={point:value,accuracy:position.coords.accuracy,label:null,resolving:true};
      setPending(candidate);setGeoNote('Fetching detected address...');
      let label=null;
      try {const result=await api('/public/map/reverse','POST',{latitude:value[0],longitude:value[1]},AbortSignal.any([controller.signal,AbortSignal.timeout(12000)]));label=result.label || null;} catch {}
      if(controller.signal.aborted) return;
      setPending({...candidate,label,resolving:false});setLocating(false);
      setGeoNote(label?'Review the approximate detected address before confirming.':'GPS coordinates received. Address lookup is unavailable. Confirm the pin if correct, or search manually.');
    },failure=>{
      if(controller.signal.aborted) return;
      setGeoNote(failure.code===1 ? 'Location permission was denied. Search for the address or place a pin.' :
        'Device location is unavailable. Search for the address or place a pin.');
      setLocating(false);
    },{enableHighAccuracy:true,timeout:8000,maximumAge:0});
  }
  function stopLiveLocation() {
    watchGeneration.current+=1;
    if (geoWatch.current!==null) navigator.geolocation.clearWatch(geoWatch.current);
    geoWatch.current=null;
    setWatching(false);
    setDevicePoint(null);
  }
  function toggleLiveLocation() {
    if (watching) {stopLiveLocation();setGeoNote('Live location stopped.');return;}
    if (!navigator.geolocation) {setGeoNote('Live location is unavailable on this device.');return;}
    setWatching(true);
    setGeoNote('Waiting for location permission…');
    const generation = ++watchGeneration.current;
    geoWatch.current=navigator.geolocation.watchPosition(({coords})=>{
      if (generation!==watchGeneration.current) return;
      const position=[coords.latitude,coords.longitude];
      if (!inRegion(position)) {
        setDevicePoint(null);
        setGeoNote('Your device is outside the India map region.');
        return;
      }
      setDevicePoint(position);
      setGeoNote('Live device location is shown as a blue dot. The accident pin is separate.'+accuracyNote(coords.accuracy));
    },failure=>{
      if (generation!==watchGeneration.current) return;
      if (failure.code===1) {
        stopLiveLocation();
        setGeoNote('Live location permission was denied. You can still place an incident pin.');
      } else {
        setGeoNote('Waiting for a new GPS fix. You can still place an incident pin.');
      }
    },{enableHighAccuracy:true,timeout:10000,maximumAge:3000});
  }
  async function submit(event) {
    event.preventDefault();
    setError('');
    if(recording){setSpeechNote('Stop recording before submitting.');return;}
    if (!point) {setError('Choose a map pin, a demo landmark, or use GPS.');return;}
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    const conditionKeys = ['alert','breathing_issue','bleeding','mobility'];
    const patient_condition = conditionKeys.some(key=>data[key]) ?
      Object.fromEntries(conditionKeys.filter(key=>data[key]).map(key=>[key,data[key]==='not_sure'?null:data[key]==='yes'])) : null;
    conditionKeys.forEach(key=>delete data[key]);
    const payload = {...data,latitude:point[0],longitude:point[1],patient_condition, photos_base64:photos.map(photo=>photo.encoded), confirmed_extraction:confirmed ? {...confirmed,observations:patient_condition || {}} : null,
      location_label:mappedPlace?.label || (mappedPlace?.source==='device'?'Device location (address unavailable)':landmark || 'Submitted map pin'),
      location_quality:mappedPlace?.source==='simulation' || landmark ? 'Approximate demo location' :
        mappedPlace?.source==='device' ? (Number.isFinite(pinAccuracy)?'Device location · accuracy ±'+Math.ceil(pinAccuracy)+' m':'Device location · accuracy unverified') :
        mappedPlace ? 'Mapped location · accuracy unverified' : 'User-selected location · accuracy unverified'};
    const signature = JSON.stringify(payload);
    if (retry.current?.signature!==signature) retry.current = {signature,token:token()};
    const tracking_token = retry.current.token;
    setBusy(true);
    try {
      setUploadProgress(photos.length?0:null);
      const result = await uploadReport({...payload,tracking_token},setUploadProgress);
      const code = result.id+'.'+tracking_token;
      setRequest({...result,code});
      setTracking(code);
      setActiveCode(code);
      setTracked(result);
      setCopyNote('');
      clearCapture();
      setPoint(null);
      setMappedPlace(null);
      setLandmark('');
      retry.current = null;
      form.reset();clearPhotos();setDescription("");setSpeechNote("");setObservations({});
      if(user) setOwned(await api('/public/my-reports'));
    } catch(err) {setError(err.message);}
    finally {setBusy(false);setUploadProgress(null);}
  }
  async function copyCode(code,label='Tracking code'){
    try {await navigator.clipboard.writeText(code);setCopyNote(label+' copied.');}
    catch {setCopyNote('Select the tracking code and copy it manually.');}
  }
  function openTracking(code,report){
    setTracking(code);setTracked(report);setActiveCode(code);setFeedback('');setCopyNote('');go("track");
  }
  async function track(event) {
    event.preventDefault();
    let code = tracking.trim();
    try {
      const url=new URL(code);
      if(url.origin===window.location.origin)code=url.hash.slice(1);
    } catch { /* A private code can be entered directly. */ }
    const [report_id,tracking_token] = code.split('.');
    setFeedback('');
    setTrackingWarning('');
    setTracked(null);
    setActiveCode('');
    if (!privateCodePattern.test(code)) {setFeedback('Enter your full private tracking code.');return;}
    try {
      const result=await api('/public/track','POST',{report_id,tracking_token});
      setTracked(result);
      setActiveCode(code);
    } catch(err) {setFeedback(err.message);}
  }
  function go(next){if(next!==view){closeCamera();stopSpeech();stopLiveLocation();clearCapture();onNavigate(next);}}
  useEffect(()=>{if(view!=='report'){closeCamera();stopSpeech();stopLiveLocation();clearCapture();}},[view]);
  const progress = ['Pending Review','Assignment pending acceptance','Assignment accepted; awaiting journey start','Ambulance dispatched','Pickup location reached; awaiting confirmation','Pickup Confirmed','Transport underway','Hospital reached; awaiting confirmation','Arrival Confirmed','Completed'];
  const step=tracked?.status==='Verified'?0:progress.indexOf(tracked?.status);
  return <main className={'public-shell public-report-refined' + (['report','track','my-reports','public-account'].includes(view) ? ' portal-premium' : '')}>
    <header className="public-top">
      <Brand/>
      <nav aria-label="Public portal" className="portal-text-nav">{[["report","Report Emergency"],["track","Track Report"]].map(([key,label])=><button type="button" key={key} className="portal-nav-link" aria-current={view===key?"page":undefined} onClick={()=>go(key)}>{label}</button>)}
        {staffSignedIn ? <a className="portal-nav-link" href="/">Back to dashboard</a> : user ?
          <details className="portal-profile"><summary>{user.username || 'Profile'} <ChevronDown size={16}/></summary><div className="portal-profile-menu"><button type="button" onClick={e=>{e.currentTarget.closest('details').open=false;go("my-reports");}}>My Reports</button><button type="button" onClick={e=>{e.currentTarget.closest('details').open=false;go("public-account");}}>My Account</button><button type="button" onClick={()=>{setOwned([]);setRequest(null);setTracking("");setActiveCode("");setTracked(null);setCopyNote("");onSignOut();}}>Sign out</button></div></details> :
          <a className="portal-nav-link" href="/?view=login">Sign in</a>}
      </nav>
    </header>
    {sessionError && <p className="error" role="alert">{sessionError}</p>}
    {sessionNotice}
    <div className="public-alert"><Phone size={16}/><p><strong>Real emergency in India? Call <a href="tel:112">112</a>.</strong> PulseRoute is an academic simulation and cannot contact emergency services.</p></div>
    <section className="public-hero">
      <div>
        <h1>{view==="track"?"Track Report":view==="public-account"?"My Account":view==="my-reports"?"My Reports":"Public Emergency Reporting"}</h1>
        <p>{view==="track"?"Follow your submitted report using your private tracking code.":view==="public-account"?"Your PulseRoute account.":view==="my-reports"?"View your submitted reports.":"Submit a simulated report for operator review. Save your private code to check its status."}</p>
      </div>
    </section>
    {view==="report" && !request && <div className="public-grid portal-report-grid">
      <section className="card">
        <div className="card-head"><div><h2>Report an emergency</h2><p>Submit a simulated incident for operator review. No account required.</p></div></div>
        <form className="panel-body" onSubmit={submit}>
          {error && <p className="error" role="alert">{error}</p>}
          <label className="field">Map shortcuts<select value={city} disabled={!cities || locating || busy}
            onChange={event=>{stopLiveLocation();setCity(event.target.value);pickPoint(null);}}>
            <option value="">India-wide map</option>{Object.entries(cities ?? {}).map(([name,entry])=><option key={name} value={name}>{entry.name}</option>)}</select></label>
          {graph && mapConfig && <>
            <PublicPlaceLookup point={point} selected={mappedPlace} onResolved={item=>setMappedPlace(previous=>({...previous,...item,source:previous?.source || item.source}))} configured={mapConfig.nationwide_search} onSelect={item=>{
              pickPoint(item.point);setCity(item.city || '');setMappedPlace(item);
            }}/>
            <div className="public-map-tools"><p>Click the map to place a pin, then drag it to adjust.</p>
              <div className="page-actions">
                <button type="button" className="secondary" disabled={locating || busy} onClick={locate}><LocateFixed size={16}/>Use my location</button>
                <button type="button" className="secondary" onClick={toggleLiveLocation}>{watching?'Stop live location':'Show live location'}</button>
              </div>
            </div>
            {geoNote && <p className="detail" role="status">{geoNote}</p>}
            {pending && <div className="patient-fields"><strong>Is this the accident location?</strong><p className="detail">{pending.label || (pending.resolving?'Fetching detected address...':'Address could not be resolved')}{accuracyNote(pending.accuracy)}</p><p className="detail">{pending.point.map(n=>n.toFixed(5)).join(', ')}</p><button type="button" className="secondary" disabled={pending.resolving} onClick={()=>{pickPoint(pending.point);setCity('');setMappedPlace({...pending,source:'device'});setPinAccuracy(pending.accuracy);setGeoNote(pending.label?'Detected address confirmed.':'Address could not be resolved; device coordinates confirmed.');}}>Confirm as accident location</button><button type="button" className="link-button" onClick={clearCapture}>Dismiss</button></div>}
            {Object.keys(graph.sites).length>0 && <label className="field">Demo landmark<select value={landmark} onChange={event=>{
              clearCapture();setLandmark(event.target.value);setMappedPlace(null);setPinAccuracy(null);setPoint(graph.nodes[graph.sites[event.target.value]] ?? null);setGeoNote('');
            }}><option value="">Choose a landmark</option>{Object.keys(graph.sites).map(site=><option key={site}>{site}</option>)}</select></label>}
            {point && <p className="detail" role="status">Location selected · {mappedPlace?.label && (mappedPlace.label+" · ")}{point[0].toFixed(5)}, {point[1].toFixed(5)}</p>}
          </>}
          <label className="field">Required assistance<select name="assistance" required defaultValue="">
            <option value="">Select assistance</option>{assistance.map(value=><option key={value}>{value}</option>)}</select></label>
          <div className="description-editor">
            <label htmlFor="emergency-description" className="description-title">What happened?</label>
            <div className="description-box"><textarea id="emergency-description" name="description" required minLength={10} maxLength={750} rows={5} value={description} onChange={event=>setDescription(event.target.value)} placeholder="Describe what happened..."/>
            <button type="button" className="description-mic" aria-label={recording?"Stop recording":"Speak your issue"} title={recording?"Stop recording":"Speak your issue"} disabled={busy} onClick={()=>{if(recording){try{recognition.current?.stop();setSpeechNote('Stopping recording...');}catch{stopSpeech();}}else startSpeech();}}>{recording?<Square size={18}/>:<Mic size={18}/>}{recording && <span className="voice-wave" aria-hidden="true">{[0,1,2,3,4].map(i=><i key={i} style={{animationDelay:i*0.12+'s'}}/>)}</span>}</button>
            </div>
            <div className="description-caption"><span>Type or speak in your preferred language.</span><details className="voice-settings"><summary>Voice language</summary><label className="field">Recognition language<select value={speechLanguage} disabled={recording} onChange={event=>setSpeechLanguage(event.target.value)}><option value="en-IN">English (India)</option><option value="hi-IN">Hindi (India)</option></select></label><small>Mixed speech accuracy varies.</small></details></div>
            <p className="detail">For privacy, avoid personal identifiers. Speech may be processed by your browser provider.</p>
            {speechNote && <p role="status" className="detail">{speechNote}</p>}
          </div>
          <section className="patient-fields photo-section final-photo"><div className="final-section-heading"><strong>Add photos</strong><span>Optional</span></div>
            <input ref={galleryInput} type="file" accept="image/jpeg,image/png,image/webp" onChange={choosePhoto} multiple hidden/>
            <div className="photo-actions">
              <button type="button" disabled={busy || cameraOpen || photoLoading || photos.length>=5} onClick={openCamera}><Camera size={24}/>Camera</button>
              <button type="button" disabled={busy || photoLoading || photos.length>=5} onClick={()=>{replacePhotoIndex.current=null;galleryInput.current?.click();}}><Images size={24}/>Gallery</button>
            </div>
            <p className="detail">{photos.length}/5 · JPEG, PNG or WebP · Up to 15 MB each. Use non-graphic images without identifiable people.</p>
            {cameraOpen && <div className="camera-preview"><video ref={cameraVideo} autoPlay muted playsInline aria-label="Camera preview" style={{width:'100%',maxHeight:350,objectFit:'contain',background:'#152c43',borderRadius:8}}/><div className="page-actions"><button type="button" className="primary" disabled={!cameraReady || photoLoading || photos.length>=5} onClick={captureCamera}>Capture photo</button><button type="button" className="secondary" onClick={closeCamera}>Close camera</button></div>{!cameraReady && <p role="status">Waiting for camera permission...</p>}</div>}
            <div className="page-actions">{photos.map((photo,index)=><div key={index}>
              <details><summary>Preview image {index+1}</summary><img src={photo.preview} alt={'Report image '+(index+1)} style={{maxWidth:'100%',maxHeight:240}}/></details>
              <img src={photo.preview} alt={'Thumbnail '+(index+1)} width="80" height="60" style={{objectFit:'cover'}}/>
              <div className="page-actions">
                <button type="button" className="secondary" disabled={busy || photoLoading} onClick={()=>{replacePhotoIndex.current=index;galleryInput.current?.click();}}>Replace</button>
                <button type="button" className="secondary" disabled={busy || photoLoading} onClick={()=>setPhotos(current=>current.filter((_,i)=>i!==index))}>Remove</button>
              </div>
            </div>)}</div>
            {photoLoading && <p role="status">Preparing photos…</p>}{photoNote && <p role="alert">{photoNote}</p>}
            {uploadProgress !== null && <label className="field">Report upload {uploadProgress}%<progress max="100" value={uploadProgress}/></label>}
          </section>
          <details className="patient-fields summary-options"><summary>English summary (optional)</summary>
            <p className="detail">Optional AI assistance sends only your description to Gemini. Use only de-identified information, without names, addresses or contact details. By choosing Generate English summary, you confirm this.</p>
            <button type="button" className="secondary" disabled={extracting || recording || description.trim().length<10} onClick={extract}>{extracting?'Extracting...':'Generate English summary'}</button>
            {extractNote && <p role="status">{extractNote}</p>}
            {suggestion && <div><label className="field">Review English summary<textarea value={suggestion.summary} maxLength={750} onChange={e=>setSuggestion({...suggestion,summary:e.target.value})}/></label>
              <p className="detail">Reported category: {suggestion.category || 'Unknown'}</p>
              {['keywords','injuries','symptoms','body_areas'].map(key=><p className="detail" key={key}>{key.replaceAll('_',' ')}: {suggestion[key]?.length?suggestion[key].map(f=>f.text+' ('+f.status+')').join(', '):'Unknown'}</p>)}
              <p className="detail">Missing or uncertain: {suggestion.missing_or_uncertain?.join(', ') || 'Unknown'}</p>
              {Object.entries(suggestion.observations).map(([k,v])=><p className="detail" key={k}>{k.replaceAll('_',' ')}: {v ? (v.value?'Yes':'No')+' — '+v.evidence : 'Unknown'}{observations[k] && ' · Existing answer retained unless you explicitly apply suggestions.'}</p>)}
              <button type="button" className="primary" disabled={!suggestion.summary.trim()} onClick={()=>{setConfirmed({summary:suggestion.summary,category:suggestion.category,keywords:suggestion.keywords,injuries:suggestion.injuries,symptoms:suggestion.symptoms,body_areas:suggestion.body_areas,missing_or_uncertain:suggestion.missing_or_uncertain});setObservations(prev=>({...prev,...Object.fromEntries(Object.entries(suggestion.observations).filter(([k,v])=>v && !prev[k]).map(([k,v])=>[k,v.value?'yes':'no']))}));setSuggestion(null);}}>Use this summary</button>
              <button type="button" className="secondary" onClick={()=>setSuggestion(null)}>Discard</button>
              <p className="detail">Review or change any observation below. Existing manual answers are never replaced automatically.</p>
            </div>}
            {confirmed && <p role="status">English summary saved. Review optional answers before submitting.</p>}
          </details>
          <details className="patient-fields public-observations final-observations"><summary><span>Additional information</span><span>Optional <ChevronDown size={17}/></span></summary>
          <p className="detail">Answer only what you know, or skip these questions.</p>
          <fieldset><legend>Patient observations</legend>
            {[['alert','Patient is alert'],['breathing_issue','Breathing difficulty'],['bleeding','Heavy bleeding'],['mobility','Can move independently']].map(([key,label])=><label className="field" key={key}>{label}
              <select name={key} value={observations[key] || ""} onChange={e=>setObservations(prev=>({...prev,[key]:e.target.value}))}><option value="">Skip question</option><option value="yes">Yes</option><option value="no">No</option><option value="not_sure">Not Sure</option></select>
            </label>)}
          </fieldset></details>
          <input className="final-contact" aria-label="Contact information (optional)" name="contact" maxLength={100} placeholder="Contact information (optional)"/>
          <p className="detail final-privacy"><ShieldCheck size={18}/> Use de-identified information. Voice and AI processing are optional.</p>
          <button className="primary final-submit" disabled={busy || locating || Boolean(pending) || recording || photoLoading || cameraOpen}>{busy?'Submitting…':'Submit Report'}</button>
        </form>
      </section>
      <aside className="card portal-location"><div className="card-head"><h2>Incident location map</h2></div><div className="panel-body">{graph && mapConfig && <>
            <PublicReportMap key={"map:"+city} graph={graph} tiles={mapConfig.street_tiles}
              point={point} focus={mappedPlace?.point} devicePoint={pending?.point ?? devicePoint} onPin={pickPoint}/>
 </>}<p className="detail">Choose the incident location by search, GPS or map pin.</p></div></aside>
      </div>}
      {view==="report" && request && <section className="card portal-single report-success">
        <CheckCircle2 className="success-mark" size={48}/>
        <h2>Report Submitted Successfully</h2>
        <p>Your simulated report has been forwarded for operator review.</p>
        <p>Tracking ID <strong>{request.id}</strong></p>
        <div className="tracking-code-box"><label htmlFor="success-tracking-code">Your private tracking code</label><div className="tracking-code-row"><input id="success-tracking-code" value={request.code} readOnly onFocus={event=>event.target.select()}/><button className="secondary" type="button" onClick={()=>copyCode(request.code)}><Copy size={17}/>Copy private code</button></div><div className="page-actions"><button type="button" className="secondary" onClick={()=>copyCode(request.id,'Tracking ID')}>Copy Tracking ID</button><button type="button" className="secondary" onClick={()=>copyCode(window.location.origin+'/?view=track#'+request.code,'Private tracking link')}>Copy private tracking link</button></div><small>Save the full code privately. You can use it at any time without signing in.</small></div>
        <div className="success-status"><strong>Current status</strong><span className="tag">{tracked?.id===request.id?tracked.status:request.status}</span></div>
        <button className="primary final-submit" type="button" onClick={()=>openTracking(request.code,request)}>Track My Report <ArrowRight size={18}/></button>
        <button className="link-button" type="button" onClick={()=>{setRequest(null);setCopyNote('');}}>Submit another report</button>
        {copyNote && <p role="status">{copyNote}</p>}
      </section>}
      {view==="track" && <section className="card portal-tracking">
          <div className="card-head"><div><h2>Track a report</h2><p>Enter the private code from your submission.</p></div></div>
          <form ref={trackForm} className="panel-body" onSubmit={track}>
            <label className="field">Tracking code<input required value={tracking} onChange={event=>setTracking(event.target.value)}
              autoComplete="off" spellCheck={false} maxLength={256} placeholder="PR-… or private tracking link"/></label>
            <button className="secondary">Check status</button>
            {feedback && <p role="alert">{feedback}</p>}
            {trackingWarning && <p role="status" className="detail">{trackingWarning}</p>}
            {tracked && <div aria-live="polite"><TrackingStatus report={tracked}/><button type="button" className="secondary" onClick={()=>copyCode(tracked.id,'Tracking ID')}>Copy Tracking ID</button></div>}
          </form>
          {tracked && <div className="public-tracking-grid panel-body">
            <div className="public-tracking-summary"><span className="tag">Academic simulation · not live GPS</span><h2>{tracked.tracking?.mission_stage ?? tracked.status}</h2>
              <div className="public-tracking-metrics"><div><small>Remaining distance</small><strong>{Number.isFinite(tracked.tracking?.remaining_km)?tracked.tracking.remaining_km.toFixed(2)+' km':'Unavailable'}</strong></div><div><small>Estimated travel time</small><strong>{Number.isFinite(tracked.tracking?.eta_minutes)?tracked.tracking.eta_minutes+' min':'Unavailable'}</strong></div></div>
              <p><strong>Destination</strong><br/>{tracked.tracking?.hospital?.name ?? 'Awaiting allocation'}</p>
              {tracked.tracking?.planned_hospital_leg && <p className="detail">Planned hospital leg · {tracked.tracking.planned_hospital_leg.km?.toFixed(2)} km · {tracked.tracking.planned_hospital_leg.eta_minutes} min simulated ETA</p>}
              <p className="detail">{tracked.tracking?.route?.source==='OSRM'?'OSRM road route':tracked.tracking?.route?'Simulation route · not verified road geometry':'Route unavailable'}{tracked.tracking?.updated_at?' · Updated '+new Date(tracked.tracking.updated_at).toLocaleTimeString():''}</p>
              {step>=0 && <ol className="portal-progress">{progress.map((label,i)=><li key={label} aria-current={i===step?'step':undefined} className={i<=step?"reached":""}>{label}</li>)}</ol>}
            </div><div>{tracked.tracking?.ambulance_point && mapConfig?.street_tiles ? <PublicTrackingMap key={tracked.id} tracking={tracked.tracking} tiles={mapConfig.street_tiles}/> : <div className="tracking-empty"><h3>{tracked.tracking?.ambulance_point?'Map configuration unavailable':'Awaiting assignment'}</h3><p>Simulated tracking appears when an ambulance is allocated. No real emergency services are contacted.</p></div>}</div>
          </div>}
        </section>}
        {view==="public-account" && <div className="portal-single card panel-body">{user?<><h2>My Account</h2><p>Signed in as {user.username}</p><RecoveryForm/><button type="button" className="secondary" onClick={()=>go("my-reports")}>My Reports</button></>:<a href="/?view=login">Sign in to access your account</a>}</div>}
        {view==="my-reports" && <div className="portal-single">{user ? <section className="card"><div className="card-head"><h2>My reports</h2></div>
          <div className="panel-body">{owned.length ? owned.map(item=><div className="owned-report" key={item.id}><TrackingStatus report={item}/><button type="button" className="secondary" onClick={()=>copyCode(item.id,'Tracking ID')}>Copy Tracking ID</button>{item.tracking_code && <div className="tracking-code-box"><label className="field">Private tracking code<input value={item.tracking_code} readOnly onFocus={e=>e.target.select()}/></label><div className="page-actions"><button type="button" className="secondary" onClick={()=>copyCode(item.tracking_code)}><Copy size={16}/>Copy</button><button type="button" className="primary" onClick={()=>openTracking(item.tracking_code,item)}>Track My Report</button></div></div>}</div>) :
            <p>Reports submitted while signed in will appear here.</p>}{copyNote && <p role="status">{copyNote}</p>}</div></section> :
          <section className="card"><div className="card-head"><h2>Public accounts</h2></div>
            <div className="panel-body"><p>Create an account to keep reports you submit while signed in together.</p>
              <a className="public-text-link" href="/?view=login">Sign in</a></div>
          </section>}
      </div>}
    {!user && !staffSignedIn && <footer className="public-footer"><a className="public-text-link" href="/?view=staff-register">Request staff access</a></footer>}
    {<Assistant key={user?.role==='public'?'public-account':'public-guest'} guest={user?.role!=='public'} open={assistantOpen} setOpen={setAssistantOpen}
      publicUser onHelp={()=>{setAssistantOpen(false);go("track");}}/>}
  </main>;
}
