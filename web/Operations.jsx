import {StaffIdentityPanel} from './StaffIdentity';
import {RecoveryForm} from './AccountRecovery';
import React, {useEffect, useState} from 'react';
import {Bell, Check, Plus, Save, TriangleAlert} from 'lucide-react';
import {api} from './Auth';

const facilities = ['Emergency','ICU','Trauma'];

export function Inventory({kind, records, canManage, nodes, city, refresh, run, working, coordinateBase}) {
  const units = kind === 'units';
  const [draft,setDraft] = useState(null);
  const [editing,setEditing] = useState(false);
  const [remove,setRemove] = useState(false);
  function open(record) {
    setEditing(Boolean(record));
    setRemove(false);
    setDraft(record ? {...record,beds:record.capacity,in_service:record.in_service ?? true} :
      {id:'',name:'',city,node:0,beds:0,facilities:['Emergency'],in_service:true,advanced:false,point:coordinateBase?.point,label:coordinateBase?.label ?? ''});
  }
  const geographic = units && city==='geographic';
  useEffect(()=>{
    if (geographic && coordinateBase) setDraft(current=>current ?
      {...current,point:coordinateBase.point,label:coordinateBase.label} : current);
  },[coordinateBase,geographic]);
  function change(key, value) {setDraft(current=>({...current,[key]:value}));}
  function save(event) {
    event.preventDefault();
    run(async()=>{
      const payload = geographic ? {...draft,node:null,point:draft.point?.map(Number)} : draft;
      await api('/'+kind+(editing?'/'+draft.id:''),editing?'PUT':'POST',payload);
      setDraft(null);
      await refresh();
    }, 'Inventory updated.');
  }
  function erase() {
    run(async()=>{
      await api('/'+kind+'/'+draft.id,'DELETE');
      setDraft(null);
      await refresh();
    }, 'Inventory updated.');
  }
  return <div className={draft?'board':'inventory'}>
    <section className="card table-wrap">
      <div className="card-head"><h2>{units?'Ambulance units':'Hospital inventory'}</h2>
        {canManage && <button className="secondary" onClick={()=>open()}><Plus size={15}/>{units?'Add unit':'Add hospital'}</button>}
      </div>
      {records.length ? <table>
        <thead><tr><th scope="col">{units?'Unit':'Hospital'}</th><th scope="col">{units?'Capability':'Facilities'}</th>
          <th scope="col">{units?'Status':'Free / total beds'}</th>{canManage && <th scope="col">Manage</th>}</tr></thead>
        <tbody>{records.map(record=><tr key={record.id}>
          <td><strong>{units?record.id:record.name}</strong>{record.point && <small className="detail">{record.label} · simulated</small>}{!units && <small className="detail">{record.id}</small>}</td>
          <td>{units?record.type:record.facilities.join(', ')}</td>
          <td>{units?<span className={'tag '+(record.available?'':'muted')}>{record.available?'Available':record.in_service===false?'Out of service':'On dispatch'}</span>:
            record.beds+' / '+record.capacity}</td>
          {canManage && <td><button className="secondary" onClick={()=>open(record)}>Edit</button></td>}
        </tr>)}</tbody>
      </table>:<p className="empty">No records to display.</p>}
    </section>
    {draft && <section className="card">
      <div className="card-head"><h2>{editing?'Edit '+draft.id:units?'New ambulance':'New hospital'}</h2>
        <button className="secondary" type="button" onClick={()=>setDraft(null)}>Close</button></div>
      <form className="panel-body" onSubmit={save}>
        <label className="field">Resource ID<input required value={draft.id} pattern="[A-Z0-9][A-Z0-9\-]{1,19}" disabled={editing} onChange={e=>change('id',e.target.value.toUpperCase())}/></label>
        {!units && <label className="field">Hospital name<input value={draft.name} minLength={2} maxLength={100} required onChange={e=>change('name',e.target.value)}/></label>}
        {geographic ? <>
          <label className="field">Base label<input maxLength={140} value={draft.label ?? ''} onChange={event=>change('label',event.target.value)}/></label>
          {[['Latitude',6.5,37.5],['Longitude',68,97.5]].map(([label,min,max],index)=><label className="field" key={label}>{label}
            <input required type="number" min={min} max={max} step="any" value={draft.point?.[index] ?? ''} onChange={event=>{
              const values = [...(draft.point ?? ['', ''])];
              values[index]=event.target.value;change('point',values);
            }}/></label>)}
          <p className="detail">Saving creates or updates a persistent simulated ambulance at this base.</p>
        </> : <label className="field">Simulation map node<select value={draft.node} onChange={e=>change('node',Number(e.target.value))}>
          {Object.entries(nodes).map(([node,point])=><option key={node} value={node}>{node} · {point[0].toFixed(3)}, {point[1].toFixed(3)}</option>)}
        </select></label>}
        {units ? <>
          <label className="check"><input type="checkbox" checked={draft.advanced} onChange={e=>change('advanced',e.target.checked)}/>Advanced life support</label>
          <label className="check"><input type="checkbox" checked={draft.in_service} onChange={e=>change('in_service',e.target.checked)}/>In service</label>
        </> : <>
          <label className="field">Bed capacity<input type="number" min={0} max={5000} required value={draft.beds} onChange={e=>change('beds',e.target.value)}/></label>
          <fieldset><legend>Facilities</legend>{facilities.map(f=><label className="check" key={f}>
            <input type="checkbox" checked={draft.facilities.includes(f)} onChange={e=>change('facilities',e.target.checked?[...draft.facilities,f]:draft.facilities.filter(x=>x!==f))}/>{f}
          </label>)}</fieldset>
        </>}
        <button className="primary wide" disabled={working || (!units && !draft.facilities.length)}><Save size={15}/>Save</button>
        {editing && (remove ? <div className="confirm"><TriangleAlert size={16}/>Remove {draft.id} from inventory?
          <button className="text-button" type="button" disabled={working} onClick={erase}>Confirm removal</button>
          <button className="secondary" type="button" onClick={()=>setRemove(false)}>Keep</button>
        </div>:<button className="text-button" type="button" onClick={()=>setRemove(true)}>Remove from inventory</button>)}
      </form>
    </section>}
  </div>;
}

function useResource(path, onError) {
  const [value,setValue] = useState(null);
  const reload = async()=>setValue(await api(path));
  useEffect(()=>{
    if (!path) return;
    let active = true;
    api(path).then(data=>{if (active) setValue(data);}).catch(error=>{if (active) onError(error);});
    return ()=>{active=false;};
  },[path,onError]);
  return [value,reload];
}

export function Notifications({events, reload, run, working, openIncident}) {
  const unread = events?.filter(event=>!event.read) ?? [];
  return <section className="card">
    <div className="card-head"><div><h2>Dispatch notifications</h2><p>{unread.length} unread</p></div>
      <button className="secondary" disabled={!unread.length || working} onClick={()=>run(async()=>{
        await api('/notifications/read','POST',{ids:unread.map(event=>event.id)});
        await reload();
      })}><Check size={15}/>Mark all read</button>
    </div>
    {events === null ? <p className="empty" role="status">Loading notifications…</p> : !events.length ?
      <p className="empty">Dispatch activity will appear here.</p> :
      events.map(event=><button className={'dispatch-row notice '+(event.read?'':'unread')} key={event.id} onClick={()=>openIncident(event.mission_id)}>
        <Bell size={17}/><span><strong>{event.location}</strong><small>{event.message}</small></span>
        <time dateTime={event.time}>{new Date(event.time).toLocaleString()}</time>
      </button>)}
  </section>;
}

export function Profile({user, roleName, units, run, working, onError, onSignedOut, approvalsOnly=false, afterDecision}) {
  const [pending,reload] = useResource(approvalsOnly?'/auth/accounts':null,onError);
  const [approval,setApproval] = useState({role:'dispatcher',unit_id:''});
  const [selected,select] = useState('');
  const [confirmReject,setConfirmReject] = useState(false);
  function password(event) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    if (fields.new_password !== fields.confirmation) {onError(new Error('The new passwords differ.'));return;}
    run(async()=>{
      await api('/auth/password','POST',{current_password:fields.current_password,new_password:fields.new_password});
      onSignedOut('Password updated. Sign in with your new password.');
    });
  }
  return <div>
    {!approvalsOnly && <section className="card">
      <div className="card-head"><div><h2>{user.username}</h2><p>{roleName}{user.unit_id?' · '+user.unit_id:''}</p></div></div>
      <form className="panel-body" onSubmit={password}>
        <h3 className="form-heading">Change password</h3>
        {['current_password','new_password','confirmation'].map((name,index)=><label className="field" key={name}>
          {['Current password','New password','Confirm new password'][index]}
          <input type="password" required autoComplete={index?'new-password':'current-password'} minLength={index?12:1} maxLength={256} name={name}/>
        </label>)}
        <button className="primary" disabled={working}>Update password</button>
      </form>
      <div className="panel-body"><RecoveryForm/>{['dispatcher','crew'].includes(user.role) && <StaffIdentityPanel role={user.role}/>}</div>
    </section>}
    {approvalsOnly && <section className="card">
      <div className="card-head"><h2>Pending Approvals</h2></div>
      {pending?.length ? <form className="panel-body" onSubmit={event=>{
        event.preventDefault();
        const current_password = new FormData(event.currentTarget).get('current_password');
        run(async()=>{await api('/auth/accounts/'+encodeURIComponent(selected),'PATCH',{...approval,current_password});select('');await reload();afterDecision?.();},'Registration approved.');
      }}>
        <label className="field">Account<select required value={selected} disabled={working} onChange={e=>{select(e.target.value);setConfirmReject(false);}}>
          <option value="">Select an account</option>{pending.map(name=><option key={name}>{name}</option>)}
        </select></label>
        <label className="field">Role<select value={approval.role} onChange={e=>setApproval({role:e.target.value,unit_id:''})}>
          <option value="dispatcher">Emergency operator</option><option value="crew">Ambulance personnel</option>
        </select></label>
        {approval.role==='crew' && <label className="field">Assigned unit<select required value={approval.unit_id} onChange={e=>setApproval({...approval,unit_id:e.target.value})}>
          <option value="">Select a unit</option>{units.map(unit=><option key={unit.id} value={unit.id}>{unit.id} · {unit.city}</option>)}
        </select></label>}
        <label className="field">Your current password<input name="current_password" type="password" required autoComplete="current-password"/></label>
        <div className="page-actions">
          <button className="primary" disabled={working || !selected || confirmReject}>Approve access</button>
          <button type="button" className="secondary" disabled={working || !selected || confirmReject}
            onClick={()=>setConfirmReject(true)}>Reject request</button>
        </div>
        {confirmReject && <div className="confirm">
          <span>Reject the registration for <strong>{selected}</strong>?</span>
          <button type="button" className="secondary" disabled={working} onClick={()=>setConfirmReject(false)}>Keep pending</button>
          <button type="button" className="secondary" disabled={working} onClick={event=>{
            const form = event.currentTarget.form;
            const password = form.elements.current_password;
            if (!password.reportValidity()) return;
            const current_password = password.value;
            run(async()=>{
            await api('/auth/accounts/'+encodeURIComponent(selected)+'/reject','POST',{current_password});
            setConfirmReject(false);
            select('');
            await reload();
            afterDecision?.();
          },'Registration rejected.');
          }}>Confirm rejection</button>
        </div>}
      </form>:<p className="empty">{pending===null?'Loading registrations…':'No pending registrations.'}</p>}
    </section>}
  </div>;
}



function Bars({title, values}) {
  const entries = Object.entries(values);
  const max = Math.max(1,...Object.values(values));
  return <section className="card">
    <div className="card-head"><h2>{title}</h2></div>
    <div className="panel-body chart">{entries.length ? entries.map(([label,value])=><div key={label} className="bar-row">
      <span>{label}</span><meter aria-label={label} max={max} value={value}/><strong>{value}</strong>
    </div>):<p>No dispatch data yet.</p>}</div>
  </section>;
}

export function Reports({onError}) {
  const [report] = useResource('/reports',onError);
  if (!report) return <p role="status">Loading reports…</p>;
  return <>
    <div className="stats evaluation">
      <div className="card stat"><div><small>Total incidents</small><strong>{report.total}</strong></div></div>
      <div className="card stat"><div><small>Units on dispatch</small><strong>{report.busy_units} / {report.fleet_units}</strong></div></div>
      <div className="card stat"><div><small>Mean demo time to scene</small><strong>{report.mean_demo_pickup_seconds===null?'—':report.mean_demo_pickup_seconds+' s'}</strong></div></div>
    </div>
    <div className="report-grid">
      <Bars title="Incident status" values={report.statuses}/>
      <Bars title="Severity distribution" values={report.severity}/>
      <Bars title="Assignments by unit" values={report.assignments}/>
    </div>
    <section className="card panel-body">
      <h2>Simulated response times</h2>
      <p>Awaiting dispatch · {report.awaiting_dispatch} · Completed · {report.statuses.Completed ?? 0} · Audited overrides · {report.severity_overrides}</p>
      <p>Modeled pickup mean · {report.performance.pickup.mean ?? '—'} min ({report.performance.pickup.sample} completed pickup legs)</p>
      <p>Modeled hospital mean · {report.performance.transport.mean ?? '—'} min ({report.performance.transport.sample} completed hospital legs)</p>
      <p className="detail">The demo clock above measures operator interaction time. Modeled minutes accumulate as the simulation advances.</p>
    </section>
    <section className="card table-wrap">
      <div className="card-head"><h2>Ambulance utilization</h2></div>
      <table><thead><tr><th>Unit</th><th>Assignments</th><th>Completed</th><th>Assignment share</th><th>Modeled busy min</th><th>Reserved over last 7 days</th></tr></thead>
        <tbody>{report.performance.units.map(unit=><tr key={unit.id}><td>{unit.id}</td><td>{unit.assignments}</td>
          <td>{unit.completed}</td><td>{unit.assignment_share}%</td><td>{unit.simulated_busy_minutes ?? '—'}</td>
          <td>{unit.reservation_percent_7d}%</td></tr>)}</tbody></table>
    </section>
    <section className="card table-wrap">
      <div className="card-head"><div><h2>Hospital recommendation reporting</h2>
        <p>{report.recorded_hospital_plans} recorded dispatch plans · {report.routes_recorded} route snapshots</p></div></div>
      {report.hospital_recommendations.length ? <table><thead><tr><th>Hospital</th><th>Offered</th><th>Selected</th></tr></thead>
        <tbody>{report.hospital_recommendations.map((item,index)=><tr key={index}>
          <td>{item.name}</td><td>{item.offered}</td><td>{item.selected}</td></tr>)}</tbody></table> :
        <p className="empty">Recommendation history is unavailable for older dispatches.</p>}
    </section>
  </>;
}
