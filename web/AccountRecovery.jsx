import React, {useEffect, useState} from 'react';
import {api} from './Auth';

export function TestSenderNotice() {
  return <p role="status">Email is in Resend test mode. Delivery is restricted to the Resend account owner's email address.</p>;
}

export function StaffEmailNotice() {
  const [testSender,setTestSender] = useState(false);
  useEffect(()=>{
    const controller = new AbortController();
    api('/recovery/status','GET',undefined,controller.signal)
      .then(status=>{if (!controller.signal.aborted) setTestSender(Boolean(status.test_sender));})
      .catch(()=>{});
    return ()=>controller.abort();
  },[]);
  return testSender ? <TestSenderNotice/> : null;
}

export function RecoveryForm({mode='enroll'}) {
  const [enabled,setEnabled] = useState(null);
  const [testSender,setTestSender] = useState(false);
  const [verified,setVerified] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState('');
  const [error,setError] = useState('');
  const [show,setShow] = useState(false);
  const redeem = mode==='reset-password' || ['verify-email','verify-staff'].includes(mode);
  const [token] = useState(()=>redeem ? window.location.hash.slice(1) : '');
  const enroll = mode==='enroll';
  const reset = mode==='reset-password';
  const title = {enroll:'Recovery email','forgot-password':'Forgot password','forgot-username':'Forgot username',
    'reset-password':'Reset password','verify-email':'Verify recovery email','verify-staff':'Verify official email'}[mode];

  useEffect(()=>{
    if (redeem && window.location.hash) history.replaceState(history.state,'',location.pathname+location.search);
  },[redeem]);

  useEffect(()=>{
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]);
    setEnabled(null);
    Promise.all([api('/recovery/status','GET',undefined,signal),
      enroll ? api('/recovery/email','GET',undefined,signal) : null])
      .then(([status,settings])=>{
        if (!controller.signal.aborted) {setEnabled(status.enabled);setTestSender(Boolean(status.test_sender));setVerified(Boolean(settings?.verified));}
      })
      .catch(()=>{if (!controller.signal.aborted) setEnabled(false);});
    return ()=>controller.abort();
  },[enroll,attempt]);

  async function submit(event) {
    event.preventDefault();
    if (busy || !enabled) return;
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    if (reset && fields.password!==fields.confirmation) {setError('Passwords must match.');return;}
    const endpoint = {enroll:'/email','forgot-password':'/request/password','forgot-username':'/request/username',
      'reset-password':'/password/reset','verify-email':'/email/verify'}[mode];
    setBusy(true);setError('');setNotice('');
    try {
      const result = await api(mode==='verify-staff'?'/staff-identity/verify':'/recovery'+endpoint,'POST',redeem?{...fields,token}:fields,AbortSignal.timeout(20000));
      form.reset();setShow(false);setNotice(result.message);
    } catch (err) {
      setError(err.name==='TimeoutError'?'The request timed out. Please try again.':err.message);
    } finally {setBusy(false);}
  }

  return <section className="patient-fields" aria-label={title}>
    <h2>{title}</h2>
    {enroll && <p>{verified?'A verified recovery address is on file.':'No verified recovery address is on file.'}</p>}
    {enabled===null && <p role="status">Checking email recovery…</p>}
    {enabled===false && <><p role="status">Email recovery is unavailable. Contact the project owner.</p>
      <button type="button" className="secondary" onClick={()=>setAttempt(n=>n+1)}>Retry</button></>}
    {enabled && testSender && !redeem && <TestSenderNotice/>}
    {enabled && redeem && !/^[A-Za-z0-9_-]{43}$/.test(token) && <p role="alert">Open the full link from your email.</p>}
    {enabled && (!redeem || /^[A-Za-z0-9_-]{43}$/.test(token)) && !(redeem && notice) && <form onSubmit={submit}>
      {!redeem && <label className="field">Recovery email<input type="email" name="email" autoComplete="email" required maxLength={254}/></label>}
      {enroll && <label className="field">Current password<input type="password" name="current_password" autoComplete="current-password" required maxLength={256}/></label>}
      {reset && <><label className="field">New password<input type={show?'text':'password'} name="password" autoComplete="new-password" required minLength={12} maxLength={256}/></label>
        <label className="field">Confirm password<input type={show?'text':'password'} name="confirmation" autoComplete="new-password" required minLength={12} maxLength={256}/></label>
        <button className="secondary" type="button" aria-pressed={show} onClick={()=>setShow(v=>!v)}>{show?'Hide passwords':'Show passwords'}</button></>}
      <div className="page-actions"><button className="primary" disabled={busy}>{busy?'Please wait…':reset?'Reset password':redeem?'Verify address':enroll?'Send verification email':'Request recovery email'}</button></div>
    </form>}
    {notice && <p role="status">{notice}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {!enroll && <a href="/?view=login">Back to sign in</a>}
  </section>;
}
