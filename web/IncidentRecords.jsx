import React, {useState} from 'react';

const levels = ['Low','Moderate','High','Critical'];

export function SeverityFields({value, onChange, optional=false}) {
  const [manualEnabled,setManualEnabled]=useState(false);
  const enabled=!optional || manualEnabled || Boolean(value);
  return <fieldset className="patient-fields">
    <legend>{optional?'Override AI severity':'Change active dispatch severity'}</legend>
    {optional && <label className="check"><input type="checkbox" checked={enabled} onChange={e=>{setManualEnabled(e.target.checked);if(!e.target.checked)onChange(null);}}/>Enable manual severity override</label>}
    {enabled && <label className="field">Override severity<select aria-label="Override severity" value={value?.level ?? ''}
      onChange={event=>onChange(event.target.value ? {level:event.target.value,reason:value?.reason ?? ''} : null)}>
      <option value="">Select severity</option>
      {levels.map(level=><option key={level}>{level}</option>)}
    </select></label>}
    {optional && !value && <p className="detail">{enabled?'Choose a simulated severity explicitly to apply an override.':'No manual override selected. An academic prediction is only available after complete observation review.'}</p>}
    {value && <label className="field">Override reason<textarea required={!optional} minLength={3} maxLength={400}
      value={value.reason} onChange={event=>onChange({...value,reason:event.target.value})}/></label>}
  </fieldset>;
}

export function PatternSummary({plan}) {
  if (!plan) return null;
  const result=plan.similar_patterns;
  return <div className="patient-fields">
    <strong>Academic simulation prediction · {plan.predicted_severity ?? 'Prediction Unavailable'}</strong>
    {plan.severity != null && plan.predicted_severity!==plan.severity && <p>Operator-selected simulated severity · {plan.severity}</p>}
    <h3>Similar simulated emergencies</h3>
    {plan.predicted_severity == null || plan.observations_reviewed === false || plan.missing_observations?.length ? <p className="detail">Historical matching unavailable until all required observations are known and reviewed.</p> : result?.sample ? <>
      <p>{result.sample} historical cases · {result.exact} exact observation matches</p>
      <p className="detail">Recorded severity · {Object.entries(result.severity ?? {}).map(([name,count])=>name+' '+count).join(' · ')}</p>
      <p className="detail">Outcomes · {Object.entries(result.outcomes ?? {}).map(([name,count])=>name+' '+count).join(' · ')}</p>
    </> : <p className="detail">No recorded cases with sufficiently similar observations.</p>}
    <small>Based on simulation history and reported observations.</small>
  </div>;
}

export function MissionRecords({mission, onRoute}) {
  return <>
    {mission.description && <p className="plain-text">{mission.description}</p>}
    <details className="patient-fields">
      <summary>Severity audit</summary>
      <p className="detail">Original AI assessment · {mission.predicted_severity ?? 'Prediction Unavailable'}</p>
      {mission.severity_history?.length ? <ul>{mission.severity_history.map((event,index)=><li key={index}>
        <strong>{event.before ?? 'Unavailable'} → {event.after ?? 'Unavailable'}</strong> · {event.actor} · {new Date(event.time).toLocaleString()}
        <p>{event.reason}</p>
      </li>)}</ul>:<p className="detail">No recorded override.</p>}
    </details>
    <details className="patient-fields">
      <summary>Hospital recommendation history</summary>
      {mission.hospital_history?.length ? <ol>{mission.hospital_history.map(item=><li key={item.id}>
        <strong>{item.name}</strong> {item.selected && '· Selected'}<p className="detail">
        Rank {item.rank} · {item.km.toFixed(1)} km · {item.eta} min simulated ETA · {item.source}</p>
        <p className="detail">{item.reason}</p>
      </li>)}</ol>:<p className="detail">Historical candidates unavailable for this record.</p>}
    </details>
    <details className="patient-fields">
      <summary>Route and rerouting history</summary>
      {mission.route_history?.length ? <ul>{mission.route_history.map((item,index)=><li key={index}>
        <strong>{item.stage} · {item.decision}</strong><p className="detail">
        {item.traffic} · {item.source} · {item.km.toFixed(1)} km · {item.eta} min · {new Date(item.time).toLocaleString()}</p>
        {item.points.length>1 && <button className="link-button" type="button" onClick={()=>onRoute(item)}>Show recorded route</button>}
      </li>)}</ul>:<p className="detail">Detailed route snapshots unavailable for this record.</p>}
    </details>
  </>;
}
