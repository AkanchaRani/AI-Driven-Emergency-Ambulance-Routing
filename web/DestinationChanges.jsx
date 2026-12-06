import React, {useState} from 'react';
import {api} from './Auth';
import './DestinationChanges.css';

const eligibleStages = new Set(['Accepted','En route to scene','At pickup','Pickup Confirmed','En route to hospital']);

function ChangeSummary({change}) {
  return <div className="destination-summary">
    <strong>{change.previous.name} → {change.proposed.name}</strong>
    <p>Reason: {change.reason}</p>
    <p className="detail">{change.status} · Requested {new Date(change.requested_at).toLocaleString()}
      {change.decided_at && <> · {new Date(change.decided_at).toLocaleString()} · {change.decided_by}</>}</p>
  </div>;
}

export function DestinationHistory({mission}) {
  if (!mission.destination_changes?.length) return null;
  return <details className="patient-fields">
    <summary>Hospital destination changes</summary>
    {mission.destination_changes.map(change=><ChangeSummary key={change.id} change={change}/>)}
  </details>;
}

export function DestinationChange({mission, crew, canDispatch, run, refresh, working}) {
  const [options,setOptions] = useState(null);
  const [warning,setWarning] = useState(false);
  const [selected,setSelected] = useState('');
  const [reason,setReason] = useState('');
  const pending = mission.destination_changes?.find(change=>change.status==='Pending');
  const endpoint = '/missions/'+encodeURIComponent(mission.id)+'/destination-change';

  function load() {
    run(async()=>{
      const result = await api(endpoint+'/options');
      setOptions(result.hospitals);
      setWarning(result.warning);
      setSelected('');
    });
  }
  function submit(event) {
    event.preventDefault();
    run(async()=>{
      await api(endpoint,'POST',{hospital_id:selected,reason:reason.trim()});
      setOptions(null);
      setSelected('');
      setReason('');
      await refresh();
    });
  }
  function decide(decision) {
    run(async()=>{
      await api(endpoint+'/'+pending.id,'PATCH',{decision});
      await refresh();
    });
  }
  const chosen = options?.find(h=>h.id===selected);
  const canRequest = crew && mission.crew_controlled && mission.scene_point && eligibleStages.has(mission.status);
  return <>
    {pending && <section className="patient-fields destination-panel">
      <h3>Pending hospital change</h3>
      <ChangeSummary change={pending}/>
      {canDispatch && <div className="page-actions">
        <button type="button" className="primary" disabled={working} onClick={()=>decide('approve')}>Approve destination</button>
        <button type="button" className="secondary" disabled={working} onClick={()=>decide('reject')}>Reject request</button>
      </div>}
    </section>}
    {canRequest && !pending && <section className="patient-fields destination-panel">
      <h3>Hospital destination</h3>
      <p className="detail">Current destination · {mission.hospital.name}
        {Number.isFinite(mission.hospital.leg?.eta) && <> · {mission.hospital.leg.eta} min simulated ETA</>}</p>
      {options===null ? <button type="button" className="secondary" disabled={working} onClick={load}>Request hospital change</button>
        : <form onSubmit={submit}>
          <p className="detail">Mapped locations only. Treatment suitability and availability are unverified.</p>
          {warning && <p role="status" className="detail">Some hospital or road estimates are unavailable.</p>}
          {options.length ? <>
            <label className="field">Alternative hospital<select required value={selected} onChange={event=>setSelected(event.target.value)}>
              <option value="">Choose a mapped hospital</option>
              {options.map(h=><option key={h.id} value={h.id}>{h.name}</option>)}
            </select></label>
            {chosen && <p className="detail">{chosen.address && <>{chosen.address} · </>}
              {chosen.road_eta===null ? 'Road estimate unavailable' : chosen.road_km.toFixed(1)+' km · '+chosen.road_eta+' min estimated driving time'}</p>}
            <label className="field">Reason<textarea required maxLength={400} rows={2} value={reason} onChange={event=>setReason(event.target.value)}/></label>
          </> : <p>No alternative mapped hospitals found.</p>}
          <div className="page-actions">
            <button type="submit" className="primary" disabled={working || !selected || !reason.trim()}>Send request</button>
            <button type="button" className="secondary" disabled={working} onClick={()=>setOptions(null)}>Close</button>
            {!options.length && <button type="button" className="secondary" disabled={working} onClick={load}>Refresh options</button>}
          </div>
        </form>}
    </section>}
    <DestinationHistory mission={mission}/>
  </>;
}
