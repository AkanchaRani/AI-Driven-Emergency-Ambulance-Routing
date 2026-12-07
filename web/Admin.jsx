import React, {useEffect, useState} from 'react';
import {api} from './Auth';

const roles = {super_admin:'Super Admin',administrator:'Administrator',dispatcher:'Emergency operator',
  crew:'Ambulance personnel',pending:'Pending',rejected:'Rejected',public:'Public user',disabled:'Disabled',supervisor:'Supervisor'};

export function AdminPermissions({run, working, onError, username, onSignedOut}) {
  const [accounts,setAccounts] = useState([]);
  const [history,setHistory] = useState([]);
  const [selected,setSelected] = useState('');
  const [search,setSearch] = useState('');
  const [managed,setManaged] = useState('');
  const [impact,setImpact] = useState(null);
  const [diagnostics,setDiagnostics] = useState(null);
  const account = accounts.find(candidate=>candidate.username===managed);
  const permissionAccount = accounts.find(candidate=>candidate.username===selected);
  const visible = accounts.filter(account => [account.username,roles[account.role],account.unit_id]
    .some(value=>value?.toLowerCase().includes(search.trim().toLowerCase())));
  async function load() {
    const [users,events] = await Promise.all([api('/admin/accounts'),api('/admin/audit')]);
    setAccounts(users);
    setHistory(events);
  }
  useEffect(()=>{load().catch(onError);},[onError]);

  function submit(event, create) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    const target = create ? data.username : selected;
    run(async()=>{
      await api('/admin/accounts'+(create?'':'/'+encodeURIComponent(target)),create?'POST':'PATCH',data);
      form.reset();
      if (!create && target===username && data.role!=='super_admin') onSignedOut('Permissions changed. Sign in again.');
      else await load();
    },'Account permissions saved.');
  }

  function manage(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const action = event.nativeEvent.submitter?.value;
    if (!action || !managed) return;
    const {current_password,confirmation} = Object.fromEntries(new FormData(form));
    const path = '/admin/accounts/'+encodeURIComponent(managed);
    const data = {current_password};
    if (action==='delete') data.confirmation = confirmation;
    if (action==='suspend') data.role = 'disabled';
    run(async()=>{
      await api(action==='suspend'?path:path+'/'+action,action==='suspend'?'PATCH':'POST',data);
      form.reset();
      setImpact(null);
      if (action==='delete') setManaged('');
      await load();
    }, action==='password-reset'?'Email provider accepted the reset request.':'Account updated.');
  }

  return <>
    <section className="card">
      <div className="card-head"><h2>User management</h2></div>
      <form className="panel-body" onSubmit={manage}>
        <label className="field">Search accounts<input value={search} disabled={working} onChange={e=>{setSearch(e.target.value);setManaged('');setImpact(null);}} placeholder="Username, role or unit"/></label>
        <label className="field">Account<select value={managed} disabled={working} onChange={e=>{setManaged(e.target.value);setImpact(null);}}>
          <option value="">Choose an account</option>
          {visible.map(a=><option key={a.username} value={a.username}>{a.username} · {roles[a.role]}{a.unit_id?' · '+a.unit_id:''}</option>)}
        </select></label>
        {account && <>
          {account.role==='pending' && <p className="detail">Use Pending Approvals to approve or reject this application.</p>}
          {account.role==='disabled' && !account.can_reactivate && <p className="detail">This legacy suspension has no recorded prior role.</p>}
          {account.last_super_admin && <p className="detail">This is the last active Super Admin.</p>}
          {!account.can_request_reset && <p className="detail">Password reset requires an active account with a verified recovery email.</p>}
          <label className="field">Your current password<input name="current_password" type="password" required autoComplete="current-password"/></label>
          <div className="page-actions">
            {account.can_request_reset && <button className="secondary" name="action" value="password-reset" disabled={working}>Send password reset</button>}
            {account.can_reactivate && <button className="secondary" name="action" value="reactivate" disabled={working}>Reactivate</button>}
            {account.can_suspend && managed!==username && <button className="secondary" name="action" value="suspend" disabled={working}>Suspend</button>}
            <button type="button" className="secondary" disabled={working || managed===username} onClick={()=>run(async()=>{
              setImpact(await api('/admin/accounts/'+encodeURIComponent(managed)+'/deletion-impact'));
            })}>Review deletion</button>
          </div>
          {impact && <div className="confirm">
            <p>{Object.entries(impact.counts).map(([label,count])=>label+' '+count).join(' · ')}</p>
            {impact.blocking.length ? <p>Deletion blocked by {impact.blocking.join(', ')}.</p> : <>
              <p>Deletion removes login and recovery access. The username stays reserved.</p>
              <label className="field">Type the exact username to confirm<input name="confirmation" autoComplete="off"/></label>
              <button className="secondary" name="action" value="delete" disabled={working}>Permanently delete account</button>
            </>}
          </div>}
        </>}
      </form>
      <details className="panel-body">
        <summary>Recovery email delivery diagnostics</summary>
        <p className="detail">Provider acceptance tracks accepted requests. Check the provider's transactional log for delivery or bounce.</p>
        <button type="button" className="secondary" disabled={working} onClick={()=>run(async()=>{
          setDiagnostics(await api('/recovery/delivery-diagnostics'));
        })}>Load delivery totals</button>
        {diagnostics && (diagnostics.days.length ? <div className="table-wrap"><table>
          <thead><tr><th>UTC date</th><th>Provider</th><th>Outcome</th><th>Count</th></tr></thead>
          <tbody>{diagnostics.days.map(row=><tr key={JSON.stringify([row.utc_day,row.provider,row.outcome])}>
            <td>{new Date(row.utc_day*86400000).toISOString().slice(0,10)}</td><td>{row.provider}</td>
            <td>{row.outcome.replaceAll('_',' ')}</td><td>{row.count}</td>
          </tr>)}</tbody>
        </table></div> : <p role="status">No delivery events recorded.</p>)}
      </details>
    </section>
    <div className="report-grid admin-permissions">
      <section className="card">
        <div className="card-head"><h2>Create privileged account</h2></div>
        <form className="panel-body" onSubmit={event=>submit(event,true)}>
          <label className="field">New username<input name="username" required maxLength={64} autoComplete="off"/></label>
          <label className="field">Initial password<input name="password" type="password" required minLength={12} maxLength={256} autoComplete="new-password"/></label>
          <label className="field">New account role<select name="role"><option value="administrator">Administrator</option><option value="super_admin">Super Admin</option></select></label>
          <label className="field">Your current password<input name="current_password" type="password" required autoComplete="current-password"/></label>
          <button className="primary" disabled={working}>Create account</button>
        </form>
      </section>
      <section className="card">
        <div className="card-head"><h2>Change account permissions</h2></div>
        <form className="panel-body" onSubmit={event=>submit(event,false)}>
          <label className="field">Account<select required value={selected} onChange={event=>setSelected(event.target.value)}>
            <option value="">Choose an account</option>{accounts.filter(a=>!a.last_super_admin && !a.unit_id && !['pending','disabled','rejected','public'].includes(a.role)).map(a=>
              <option key={a.username} value={a.username}>{a.username} · {roles[a.role]}</option>)}
          </select></label>
          <label className="field">New role<select name="role" required defaultValue="">
            <option value="">Choose a role</option><option value="administrator">Administrator</option>
            <option value="super_admin">Super Admin</option><option value="dispatcher">Emergency operator</option>
            {permissionAccount?.can_suspend && <option value="disabled">Suspend account</option>}
          </select></label>
          <label className="field">Your current password<input name="current_password" type="password" required autoComplete="current-password"/></label>
          <button className="primary" disabled={working}>Save permissions</button>
        </form>
      </section>
    </div>
    <section className="card table-wrap admin-permissions">
      <div className="card-head"><h2>Permission audit</h2></div>
      {history.length ? <table>
        <thead><tr><th>Time</th><th>Actor</th><th>Account</th><th>Action</th><th>Role change</th></tr></thead>
        <tbody>{history.map((event,index)=><tr key={index}>
          <td>{new Date(event.occurred_at).toLocaleString()}</td><td>{event.actor}</td><td>{event.target}</td>
          <td>{event.action}</td><td>{roles[event.before_role] ?? '—'} → {roles[event.after_role] ?? event.after_role}</td>
        </tr>)}</tbody>
      </table>:<p className="empty">No permission changes recorded.</p>}
    </section>
  </>;
}
