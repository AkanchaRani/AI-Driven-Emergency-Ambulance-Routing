import React, {useEffect, useRef, useState} from 'react';
import {ArrowLeft, CheckCircle2, Eye, EyeOff, KeyRound, MailCheck, UserRound} from 'lucide-react';
import {api} from './Auth';

export function EmailField({label}) {
  function validate(event) {
    const input = event.currentTarget;
    const [local,domain,...extra] = input.value.trim().split('@');
    const valid = extra.length===0 && /^[a-z0-9.!#$%&'*+/=?^_\x60{|}~-]{1,64}$/i.test(local)
      && !local.startsWith('.') && !local.endsWith('.') && !local.includes('..')
      && domain?.includes('.') && domain.split('.').every(part=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(part));
    input.setCustomValidity(!input.value || valid ? '' : 'Enter a valid email address, such as name@example.com.');
  }
  return <label className="field">{label}<input name="email" type="email" autoComplete="email"
    required maxLength={254} onInput={validate}/></label>;
}

export function PasswordField({label,name,autoComplete,minLength=1}) {
  const [show,setShow] = useState(false);
  return <div className="field">
    <label htmlFor={'auth-'+name}>{label}</label>
    <div className="auth-password">
      <input id={'auth-'+name} name={name} type={show?'text':'password'} autoComplete={autoComplete}
        minLength={minLength} maxLength={256} required/>
      <button type="button" aria-label={(show?'Hide ':'Show ')+label.toLowerCase()}
        aria-pressed={show} onClick={()=>setShow(v=>!v)}>{show?<EyeOff size={19}/>:<Eye size={19}/>}</button>
    </div>
  </div>;
}

export function TestSenderNotice() {
  return <p className="auth-mail-notice" role="status">Email test mode. Only the Resend account owner’s mailbox can receive messages.</p>;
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

export function RecoveryForm({mode='enroll',onBack}) {
  const heading = useRef(null);
  const inline = Boolean(onBack);
  useEffect(()=>{if (inline) heading.current?.focus();},[inline]);
  const [enabled,setEnabled] = useState(null);
  const [testSender,setTestSender] = useState(false);
  const [verified,setVerified] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState('');
  const [error,setError] = useState('');
  const redeem = mode==='reset-password' || ['verify-email','verify-staff','verify-registration'].includes(mode);
  const [token] = useState(()=>redeem ? window.location.hash.slice(1) : '');
  const enroll = mode==='enroll';
  const signup = mode==='verify-registration';
  const reset = mode==='reset-password';
  const needsPassword = reset || signup;
  const title = {enroll:'Recovery email','forgot-password':'Forgot password','forgot-username':'Forgot username',
    'reset-password':'Reset password','verify-registration':'Finish creating your account','verify-email':'Verify recovery email','verify-staff':'Verify official email'}[mode];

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
    if (needsPassword && fields.password!==fields.confirmation) {setError('Passwords must match.');return;}
    const endpoint = {enroll:'/email','forgot-password':'/request/password','forgot-username':'/request/username',
      'reset-password':'/password/reset','verify-email':'/email/verify'}[mode];
    setBusy(true);setError('');setNotice('');
    try {
      const result = await api(signup?'/public/register/verify':mode==='verify-staff'?'/staff-identity/verify':'/recovery'+endpoint,'POST',redeem?{...fields,token}:fields,AbortSignal.timeout(20000));
      form.reset();setNotice(result.message);
    } catch (err) {
      setError(err.name==='TimeoutError'?'The request timed out. Please try again.':err.message);
    } finally {setBusy(false);}
  }

  const help = {
    'forgot-password':'Enter the recovery email you verified in your PulseRoute account.',
    'forgot-username':'Enter your verified recovery email to request your username.',
    'verify-registration':'Choose your password to confirm your email and create your public account.',
    'verify-email':'Confirm mailbox ownership to enable account recovery.',
    'verify-staff':'Confirm access to the official mailbox on your staff application.',
    'reset-password':'Choose a new password with at least 12 characters.',
  };
  const Icon = mode==='forgot-username' ? UserRound : mode.startsWith('verify') ? MailCheck : KeyRound;
  return <section className={enroll?'patient-fields auth-enrollment':'login-form auth-recovery'} aria-label={title}>
    {!enroll && <span className="auth-mode-icon" aria-hidden="true"><Icon size={24}/></span>}
    <h2 tabIndex={onBack ? -1 : undefined} ref={heading}>{title}</h2>
    {!enroll && <p>{help[mode]}</p>}
    {enroll && <p>{verified?'A verified recovery address is on file.':'No verified recovery address is on file.'}</p>}
    {enabled===null && <p role="status">Checking email recovery…</p>}
    {enabled===false && <><p role="status">Email recovery is unavailable. Contact the project owner.</p>
      <button type="button" className="secondary" onClick={()=>setAttempt(n=>n+1)}>Retry</button></>}
    {enabled && testSender && !redeem && <TestSenderNotice/>}
    {enabled && redeem && !/^[A-Za-z0-9_-]{43}$/.test(token) && <p role="alert">Open the full link from your email.</p>}
    {enabled && (!redeem || /^[A-Za-z0-9_-]{43}$/.test(token)) && !(redeem && notice) && <form onSubmit={submit}>
      {!redeem && <EmailField label="Recovery email"/>}
      {enroll && <PasswordField label="Current password" name="current_password" autoComplete="current-password"/>}
      {needsPassword && <>
        <PasswordField label="New password" name="password" autoComplete="new-password" minLength={12}/>
        <PasswordField label="Confirm password" name="confirmation" autoComplete="new-password" minLength={12}/>
      </>}
      <div className="page-actions"><button className="primary" disabled={busy}>{busy?'Please wait…':reset?'Reset password':signup?'Verify and create account':redeem?'Verify address':enroll?'Send verification email':'Request recovery email'}</button></div>
    </form>}
    {notice && <p className="auth-feedback" role="status"><CheckCircle2 size={18}/><span>{notice}</span></p>}
    {error && <p className="error" role="alert">{error}</p>}
    {!enroll && !redeem && <p className="auth-owner-help">No verified recovery email? Contact the project owner through your existing team contact. If you can still sign in, enroll a recovery address in account settings.</p>}
    {!enroll && (onBack
      ? <button type="button" className="auth-back auth-link-button" onClick={onBack}><ArrowLeft size={16}/>Back to sign in</button>
      : <a className="auth-back" href="/?view=login"><ArrowLeft size={16}/>Back to sign in</a>)}
  </section>;
}
