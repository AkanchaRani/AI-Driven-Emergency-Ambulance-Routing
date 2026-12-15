import React, {useEffect, useState} from 'react';
import {api} from './Auth';
import {PlaceSearch} from './PlaceSearch';

export function mappedServiceComparison(departments, requirements) {
  const tags = new Set((departments ?? []).map(value=>value.trim().toLowerCase()));
  return requirements.map(requirement=>({
    requirement, listed:tags.has(requirement.toLowerCase())
  }));
}

export function GeographicCredit() {
  return <small className="detail"><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors · ODbL</a>
    {' · '}<a href="https://www.openstreetmap.org/fixthemap">Report a map issue</a></small>;
}

export function HospitalDetails({hospital, showReason=false}) {
  return <div>
    <strong><a href={hospital.osm_url} target="_blank" rel="noreferrer">{hospital.name}</a></strong>
    <p className="detail">{hospital.address || 'Address unavailable in OpenStreetMap'} · {hospital.point.map(n=>n.toFixed(5)).join(', ')}</p>
    <p className="detail">{hospital.phone ? 'Listed contact '+hospital.phone : 'Contact unavailable in OpenStreetMap'}</p>
    <p className="detail">Source: {hospital.information_source || 'OpenStreetMap'} · <a href={hospital.osm_url} target="_blank" rel="noreferrer">Mapped record</a></p>
    <p className="detail">{hospital.website ? <a href={hospital.website} target="_blank" rel="noreferrer">Listed website</a> : 'Website unavailable in source'}</p>
    <p className="detail">Published department tags: {hospital.departments?.length ? hospital.departments.join(', ') : 'Unknown'} (not clinically verified)</p>
    <p className="detail">Treatment suitability unknown · Emergency availability unverified · Beds unknown · ICU availability unknown</p>
    {hospital.travel_rank && <p className="detail">Travel comparison rank {hospital.travel_rank} · Simulated traffic: {hospital.simulated_traffic}</p>}
    {showReason && <p className="detail">{hospital.reason} {hospital.leg && <strong>{hospital.leg.source==='OSRM' ?
      hospital.leg.km.toFixed(1)+' km by road · '+hospital.leg.road_eta+' min estimated driving' :
      hospital.leg.km.toFixed(1)+' km straight-line · '+hospital.leg.eta+' min simulated ETA'}</strong>}</p>}
  </div>;
}

export function HospitalDirectory({cities, city, initialPlace, mapData, renderMap, onError}) {
  const [place,setPlace] = useState(initialPlace || null);
  const [result,setResult] = useState(null);
  const [filter,setFilter] = useState('');
  const [withContact,setWithContact] = useState(false);
  const [error,setError] = useState('');
  const [retry,setRetry] = useState(0);
  const origin = place?.point ?? cities[city]?.center;
  useEffect(()=>{
    if (!origin) return;
    const controller = new AbortController();
    api('/geography/hospitals','POST',{point:origin},controller.signal).then(value=>{if (!controller.signal.aborted) setResult(value);}).catch(err=>{
      if (controller.signal.aborted) return;
      if (err.status===401) onError(err);
      else setError(err.message);
    });
    return ()=>controller.abort();
  },[origin,retry,onError]);

  function select(item) {
    setResult(null);
    setError('');
    setPlace(item);
  }

  const records = (result?.hospitals ?? []).filter(hospital=>
    [hospital.name,hospital.address].some(value=>value?.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase())) &&
    (!withContact || hospital.phone));
  return <section className="card map-card geographic-directory">
    <div className="card-head"><div><h2>Hospital Directory</h2><p>Real hospital geography from OpenStreetMap</p></div></div>
    <PlaceSearch selected={place} onSelect={select} onClear={()=>select(null)} onError={onError}/>
    <div className="panel-body directory-controls">
      <label className="field">Browse city<select value={place?.city ?? (place ? '' : city)} onChange={event=>{
        const key=event.target.value;
        select({point:cities[key].center,city:key,label:cities[key].name,source:'OpenStreetMap'});
      }}><option value="" disabled>Selected map area</option>
        {Object.entries(cities).map(([key,entry])=><option value={key} key={key}>{entry.name}</option>)}
      </select></label>
      <label className="field">Filter by hospital name or address<input value={filter} onChange={event=>setFilter(event.target.value)}/></label>
      <label className="check"><input type="checkbox" checked={withContact} onChange={event=>setWithContact(event.target.checked)}/>Listed contact only</label>
    </div>
    {mapData && renderMap(records,place,select)}
    <div className="panel-body">
      <GeographicCredit/>
      <p className="detail">Listings describe mapped geography. PulseRoute cannot verify care or contact hospitals.</p>
      {!result && !error && <p role="status">Finding nearby hospitals…</p>}
      {(result?.warning || error) && <p role="status">{error || (result?.warning==='cached_map_data'?'Showing saved OpenStreetMap records from 15 December 2026. Live availability is unverified.':'Hospital data service unavailable or busy.')}{' '}
        <button type="button" className="secondary" onClick={()=>{setError('');setResult(null);setRetry(n=>n+1);}}>Retry hospital search</button></p>}
      {result && !result.warning && !records.length && <p>No mapped hospitals match this area and filter.</p>}
      {records.length > 0 && <ul className="directory-list">{records.map(hospital=><li key={hospital.id}>
        <HospitalDetails hospital={hospital}/></li>)}</ul>}
    </div>
  </section>;
}
