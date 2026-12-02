import React, {useEffect, useState} from 'react';
import {api} from './Auth';

const roles = {super_admin:'Super Admin',administrator:'Administrator',dispatcher:'Emergency operator',
  crew:'Ambulance personnel',pending:'Pending',rejected:'Rejected',public:'Public user',disabled:'Disabled',supervisor:'Supervisor'};

export function AdminPermissions({run, working, onError, username, onSignedOut}) {
  const [accounts,setAccounts] = useState([]);
  const [history,setHistory] = useState([]);
  const [selected,setSelected] = useState('');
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

  return <>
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
            <option value="">Choose an account</option>{accounts.filter(a=>!['pending','disabled','rejected','public'].includes(a.role)).map(a=>
              <option key={a.username} value={a.username}>{a.username} · {roles[a.role]}</option>)}
          </select></label>
          <label className="field">New role<select name="role" required defaultValue="">
            <option value="">Choose a role</option><option value="administrator">Administrator</option>
            <option value="super_admin">Super Admin</option><option value="dispatcher">Emergency operator</option>
            <option value="disabled">Disable account</option>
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
          <td>{event.action}</td><td>{roles[event.before_role] ?? '—'} → {roles[event.after_role]}</td>
        </tr>)}</tbody>
      </table>:<p className="empty">No permission changes recorded.</p>}
    </section>
  </>;
}
