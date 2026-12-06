import React, {useEffect,useState} from 'react';
import {api} from './Auth';
import {StaffEmailNotice} from './AccountRecovery';

export function StaffFields({role}) {
  return <>
    <label className="field">Full name<input name="full_name" required maxLength={120}/></label>
    <label className="field">Employee ID<input name="employee_id" required pattern={String.raw`[A-Za-z0-9\-]{2,40}`}/></label>
    <label className="field">Organization<input name="organization" required maxLength={120}/></label>
    <label className="field">Official email<input name="email" type="email" required maxLength={254}/></label>
    {role ? <input type="hidden" name="role" value={role}/> : <label className="field">Requested role<select name="role"><option value="dispatcher">Emergency Operator</option><option value="crew">Ambulance Personnel</option></select></label>}
  </>;
}

export function StaffIdentityPanel({registry=false, manage=false, role}) {
  const [records,setRecords]=useState([]);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  const refresh=()=>api('/staff-identity/registry').then(setRecords);
  useEffect(()=>{if (registry) refresh().catch(err=>setStatus(err.message));},[registry]);
  async function action(callback) {
    setBusy(true);setStatus('');
    try {await callback();} catch (err) {setStatus(err.message);} finally {setBusy(false);}
  }
  function submit(event) {
    event.preventDefault();
    const form=event.currentTarget;
    const data=Object.fromEntries(new FormData(form));
    action(async()=>{
      const result=await api(registry?'/staff-identity/registry':'/staff-identity/enroll','POST',data,AbortSignal.timeout(20000));
      form.reset();
      if (registry) await refresh();
      setStatus(result?.message || 'Registry record added.');
    });
  }
  return <section className="card panel-body">
    <h2>{registry?'Staff Registry':'Academic staff identity enrollment'}</h2>
    <p>Use fictional staff records for this academic simulation. Mailbox verification confirms access to an address only.</p>
    {(!registry || manage) && <details><summary>{registry?'Add authorized staff record':'Enroll an existing staff account'}</summary><form onSubmit={submit}>
      {!registry && <StaffEmailNotice/>}
      <StaffFields role={role}/>
      {registry ? <label className="field">Employment status<select name="status"><option value="active">Active</option><option value="suspended">Suspended</option></select></label> :
        <label className="field">Current password<input type="password" name="current_password" autoComplete="current-password" required maxLength={256}/></label>}
      <button className="primary" disabled={busy}>{registry?'Add registry record':'Send verification link'}</button>
    </form></details>}
    {registry && <><h3>Verification Management</h3>
      <button type="button" className="secondary" disabled={busy} onClick={()=>action(refresh)}>Refresh verification status</button>
      {!records.length && <p>No registry entries loaded.</p>}
      {records.map(row=><div className="patient-fields" key={row.employee_id}>
        <strong>{row.full_name} · {row.employee_id}</strong>
        <p>{row.organization} · {row.email}</p>
        <p>{row.role==='crew'?'Ambulance Personnel':'Emergency Operator'} · {row.status}</p>
        <p>{row.username || 'No application'} · {row.verified?'Mailbox verified':'Mailbox unverified'}{row.account_role?' · '+row.account_role:''}{row.legacy?' · Existing account':''}</p>
        {manage && <button type="button" className="secondary" disabled={busy} onClick={()=>action(async()=>{
          await api('/staff-identity/registry/'+encodeURIComponent(row.employee_id),'PATCH',{status:row.status==='active'?'suspended':'active'});
          await refresh();
        })}>{row.status==='active'?'Suspend':'Reactivate'}</button>}
      </div>)}
    </>}
    {status && <p role="status">{status}</p>}
  </section>;
}
