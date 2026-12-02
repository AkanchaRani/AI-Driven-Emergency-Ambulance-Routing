import React, {useEffect, useRef, useState} from 'react';
import {Search, X} from 'lucide-react';
import {api} from './Auth';

const areaKinds = new Set(['city','district','county','state','locality','town','village','postcode']);
function pointDescription(item) {
  if (item.source==='simulation') return 'Approximate demo point';
  if (item.source==='device') return 'Device coordinates · approximate address';
  return areaKinds.has(item.kind) ? 'Approximate area point' : 'Mapped point · verify location';
}

export function PlaceSearch({onSelect, onClear, selected, onError, incident=false, autocomplete=false}) {
  const [query,setQuery] = useState('');
  const [outcome,setOutcome] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const active = useRef(null);
  const scheduled = useRef(null);
  function cancelSearch() {
    active.current?.abort();
    active.current = null;
    setBusy(false);
  }
  useEffect(()=>()=>active.current?.abort(),[]);
  useEffect(()=>{clearTimeout(scheduled.current);cancelSearch();setQuery(selected?.label || "");setOutcome(null);setError("");},[selected]);
  async function search(event) {
    event?.preventDefault();
    clearTimeout(scheduled.current);
    const text = query.trim();
    if (text.length<2) return;
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    const timeout = setTimeout(()=>controller.abort('timeout'),16000);
    setError('');
    setOutcome(null);
    setBusy(true);
    try {
      const result = await api('/geography/search','POST',{query:text},controller.signal);
      if (active.current===controller && !controller.signal.aborted) setOutcome(result);
    } catch (err) {
      if (active.current!==controller) return;
      if (controller.signal.reason==='timeout') setError('Address lookup timed out. Try again or place a map pin.');
      else if (controller.signal.aborted) return;
      else if (err.status===401) onError(err);
      else setError(err.message);
    } finally {
      clearTimeout(timeout);
      if (active.current===controller) {active.current=null;setBusy(false);}
    }
  }
  useEffect(()=>{
    if (!autocomplete || query.trim().length<3 || query===selected?.label) return;
    scheduled.current = setTimeout(()=>search(),700);
    return ()=>clearTimeout(scheduled.current);
  },[autocomplete,query,selected?.label]);
  return <div className="place-search">
    <form className="place-form" onSubmit={search}>
      <input aria-label={incident?"Accident address":"Search public address or city"}
        placeholder={incident?"Search accident location or PIN code":"Search a public place or city"} value={query}
        onChange={event=>{cancelSearch();setOutcome(null);setError("");setQuery(event.target.value);}} required minLength={2} maxLength={240}/>
      <button className="secondary" disabled={busy}><Search size={16}/>Search map</button>
    </form>
    {busy && <p role="status">Searching places…</p>}
    {error && <p role="alert">{error}</p>}
    {outcome?.warning && <p role="status">{outcome.warning==='rate_limited'
      ? 'Address lookup is rate-limited. Try again shortly or adjust the map pin.'
      : 'Address lookup is temporarily unavailable. Try again or adjust the map pin.'}</p>}
    {outcome && !outcome.warning && !outcome.results.length && <p>No matches. Add a district, state, or PIN code, or adjust the map pin.</p>}
    {Boolean(outcome?.results.length) && <ul className="place-results">
      {outcome.results.map((item,index)=><li key={index}>
        <button className="link-button" onClick={()=>{cancelSearch();setQuery(item.label);onSelect(item);setOutcome(null);}}>{item.label}</button>
        <small className="detail">{pointDescription(item)} · {item.point.map(n=>n.toFixed(5)).join(', ')}</small>
      </li>)}
    </ul>}
    {outcome?.provider==='OpenStreetMap' && <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>}
    {selected && <div className="place-selected"><span>Selected location · {selected.label || 'Address could not be resolved'} <small className="detail">
      {pointDescription(selected)} · {selected.point.map(n=>n.toFixed(5)).join(', ')}</small></span>
      <button type="button" className="icon-button" aria-label="Clear place preview" onClick={()=>{cancelSearch();setOutcome(null);setQuery("");onClear();}}><X size={14}/></button></div>}
  </div>;
}
