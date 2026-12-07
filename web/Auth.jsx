import {StaffFields} from './StaffIdentity';
import {EmailField, PasswordField, RecoveryForm, StaffEmailNotice} from './AccountRecovery';
import LandingPreview from './LandingPreview';
import './AuthExperience.css';
import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Activity, ArrowRight, ShieldCheck, Siren, UserRound} from 'lucide-react';

export async function api(path, method='GET', body, signal) {
  const response = await fetch('/api'+path, {
    method, signal, headers:body ? {'Content-Type':'application/json'} : {}, body:JSON.stringify(body)
  });
  if (response.status === 204) return null;
  const data = response.headers.get('content-type')?.includes('application/json') ? await response.json() : null;
  if (!response.ok) {
    const error = new Error(typeof data?.detail === 'string' ? data.detail : 'Check the inputs and try again.');
    error.status = response.status;
    throw error;
  }
  if (data === null) throw new Error('The service returned an unexpected response. Please try again.');
  return data;
}

export function Brand() {
  return <div className="brand"><div className="brand-icon"><Activity size={23}/></div>
    <div><strong>PulseRoute</strong><small>EMERGENCY DISPATCH</small></div></div>;
}

const recoveryViews = ['forgot-password','forgot-username','verify-email','verify-registration','reset-password','verify-staff'];

function currentView() {
  const view = new URLSearchParams(window.location.search).get('view');
  if (view==='public-home') return 'report';
  if (view==='login') return 'signin';
  if (recoveryViews.includes(view)) return view;
  return ['report','track','public-account','my-reports','create-account','staff-register','public-register','landing-preview'].includes(view) ? view : 'home';
}

export function Session({Dashboard, Portal}) {
  const [user,setUser] = useState(undefined);
  const [error,setError] = useState('');
  const [mode,setMode] = useState(currentView);
  const [signupSentAt,setSignupSentAt] = useState(0);
  const [clock,setClock] = useState(Date.now);
  const cooldown = Math.max(0, Math.ceil((signupSentAt + 60000 - clock)/1000));
  useEffect(()=>{
    if (!signupSentAt) return;
    const timer = setInterval(()=>setClock(Date.now()),1000);
    return ()=>clearInterval(timer);
  },[signupSentAt]);
  const [inlineRecovery,setInlineRecovery] = useState(null);
  const recoveryTrigger = useRef(null);
  const registration = mode==='staff-register' || mode==='public-register';
  const [notice,setNotice] = useState('');
  const [busy,setBusy] = useState(false);
  const check = useRef(null);
  const [sessionStatus,setSessionStatus] = useState('checking');

  const verifySession = useCallback(async ()=>{
    check.current?.abort();
    const controller = new AbortController();
    check.current = controller;
    setSessionStatus('checking');
    const slow = setTimeout(()=>{
      if (!controller.signal.aborted) setSessionStatus('starting');
    },2500);
    try {
      const verified = await api('/auth/me','GET',undefined,
        AbortSignal.any([controller.signal,AbortSignal.timeout(65000)]));
      if (!controller.signal.aborted) {
        setUser(verified);
        setSessionStatus('ready');
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err.status===401) {
        setUser(null);
        setSessionStatus('ready');
      } else {
        setSessionStatus('unavailable');
      }
    } finally {
      clearTimeout(slow);
      if (check.current===controller) check.current=null;
    }
  },[]);

  const recoveryView = recoveryViews.includes(mode);
  const previewOnly = mode==='landing-preview' || recoveryView;
  useEffect(()=>{
    if (previewOnly) return;
    verifySession();
    return ()=>check.current?.abort();
    // Keep one session check across navigation within the public portal.
  },[verifySession,previewOnly]);

  const sessionNotice = sessionStatus==='starting' || sessionStatus==='unavailable' ?
    <div className="session-notice">
      <p role="status">{sessionStatus==='starting'
        ? 'PulseRoute’s free backend may be waking up. You can keep browsing while it connects.'
        : 'PulseRoute couldn’t connect. The free backend may still be starting.'}</p>
      {sessionStatus==='unavailable' && <button className="secondary" type="button" disabled={busy} onClick={verifySession}>Retry connection</button>}
    </div> : null;

  useEffect(()=>{
    if (user?.role==='public' && !recoveryView && !['report','track','public-account','my-reports','landing-preview'].includes(mode)) {
      window.history.replaceState(null,'','/?view=report');
      setMode('report');
    }
  },[user,mode,recoveryView]);

  async function signIn(event) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    if (busy) return;
    check.current?.abort();
    setSessionStatus('ready');
    setBusy(true);
    setError('');
    setNotice('');
    const slow = setTimeout(()=>setSessionStatus('starting'),2500);
    const signal = AbortSignal.timeout(65000);
    try {
      if (registration) {
        const result = await api(mode==='public-register'?'/public/register':'/auth/register','POST',fields,signal);
        setNotice(result.message);
        if (mode==='public-register') {
          const sentAt = Date.now();
          setSignupSentAt(sentAt);
          setClock(sentAt);
          return;
        }
        window.history.replaceState(null,'','/?view=login');
        setMode('signin');
      } else {
        setUser(await api('/auth/login','POST',fields,signal));
      }
    }
    catch (err) {
      if (err.name==='TimeoutError' || err instanceof TypeError || (!registration && err.status>=500)) setSessionStatus('unavailable');
      else setError(err.message);
    }
    finally {clearTimeout(slow);setSessionStatus(status=>status==='starting'?'ready':status);setBusy(false);}
  }

  useEffect(()=>{
    const sync=()=>{setInlineRecovery(null);setMode(currentView());};
    window.addEventListener('popstate',sync);
    return ()=>window.removeEventListener('popstate',sync);
  },[]);
  if (mode==='landing-preview' || (mode==='home' && !user)) return <LandingPreview sessionNotice={sessionNotice}/>;
  if (!recoveryView && (['report','track','public-account','my-reports'].includes(mode) || user?.role==='public')) return <Portal view={mode==='signin'?'report':mode} onNavigate={next=>{window.history.pushState(null,'','/?view='+next);setMode(next);window.scrollTo(0,0);}}
    user={user?.role==='public' ? user : null} staffSignedIn={Boolean(user && user.role!=='public')}
    onSignOut={async()=>{
      try {
        await api('/auth/logout','POST');
        window.history.replaceState(null,'','/?view=report');
        setMode('report');
        setError('');
        setUser(null);
      } catch (err) {setError(err.message);}
    }} sessionError={error} sessionNotice={sessionNotice}/>;
  if (user && !recoveryView) return <Dashboard user={user} onSignedOut={message=>{
    window.history.replaceState(null,'','/?view=login');
    setMode('signin');setNotice(message ?? '');setError('');setUser(null);
  }}/>;
  function openRecovery(event, view) {
    recoveryTrigger.current = event.currentTarget.dataset.recovery;
    setInlineRecovery(view);
  }
  function closeRecovery() {
    setInlineRecovery(null);
    requestAnimationFrame(()=>document.querySelector('[data-recovery="'+recoveryTrigger.current+'"]')?.focus());
  }

  return <main className="login-screen auth-experience">
    <section className="login-intro">
      <div className="auth-story"><h1>From first report<br/>to <em>hospital arrival.</em></h1>
        <p>Practice reporting, dispatch coordination and ambulance tracking in a simulated response.</p></div>

      <svg className="auth-ecg" viewBox="0 0 420 50" preserveAspectRatio="none" aria-hidden="true"><path d="M0 28h220l12-9 11 9h15l10-24 11 43 11-19h130"/></svg>
    </section>
    <section className="login-content">
      <div className="login-entry">
          <a href="/" className="auth-brand" aria-label="PulseRoute home"><Brand/></a>
          {sessionNotice}
          {inlineRecovery ? <RecoveryForm key={inlineRecovery} mode={inlineRecovery} onBack={closeRecovery}/> : recoveryView ? <RecoveryForm key={mode} mode={mode}/> : mode==='create-account' ? <section className="login-form" aria-labelledby="account-options-title">
            <h2 id="account-options-title">Create Account</h2>
            <p>Choose how you want to use PulseRoute.</p>
            <div className="account-options">
              <a className="account-option" href="/?view=public-register">
                <span className="icon teal"><UserRound size={19}/></span>
                <div><strong>Public Account</strong><small>Submit and track your own simulated reports.</small></div>
                <ArrowRight size={16} aria-hidden="true"/>
              </a>
              <a className="account-option" href="/?view=staff-register">
                <span className="icon teal"><ShieldCheck size={19}/></span>
                <div><strong>Request Staff Access</strong><small>Verification and administrator approval are required.</small></div>
                <ArrowRight size={16} aria-hidden="true"/>
              </a>
            </div>
            <div className="login-links"><a href="/?view=login">Back to sign in</a></div>
          </section> : <form className="login-form" onSubmit={signIn} key={mode}>
            <span className="auth-mode-icon" aria-hidden="true"><ShieldCheck size={24}/></span>
            <h2>{mode==='public-register'?'Create public account':registration?'Request staff access':'Sign in'}</h2>
            <p>{mode==='public-register'?'Verify your email before choosing a password. The link expires in 15 minutes. Your verified email will also be used for account recovery.':registration?'Enter the details from your staff registry record. Verify your official email, then wait for administrator approval.':'Use your PulseRoute account to open your workspace.'}</p>
            {notice && <div className="success" role="status">{notice}</div>}
            {error && <div className="error" role="alert">{error}</div>}
            {registration && <StaffEmailNotice/>}
            {mode==='staff-register' && <StaffFields/>}
            <label className="field">Username<input name="username" autoComplete="username" required maxLength={registration?30:64}
              minLength={registration?3:1} pattern={registration?String.raw`[A-Za-z0-9][A-Za-z0-9._\-]{2,29}`:undefined}
              title={registration?'Use 3–30 letters, numbers, dots, underscores or hyphens. Start with a letter or number.':undefined}/></label>
            {registration && <p className="detail">3–30 letters, numbers, dots, underscores or hyphens. Start with a letter or number.</p>}
            {mode==='public-register'
              ? <EmailField label="Email address"/>
              : <PasswordField label="Password" name="password" autoComplete={registration?"new-password":"current-password"} minLength={registration?12:1}/>}
            <button className="primary wide" disabled={busy || (mode==='public-register' && cooldown>0)}>{busy?'Please wait…':mode==='public-register'?(signupSentAt ? 'Resend verification email' + (cooldown ? ' ('+cooldown+'s)' : '') : 'Send verification link'):registration?'Request access':'Sign in'}<ArrowRight size={16}/></button>
            <div className="login-links">
              {registration ? <>
                <a href="/?view=create-account">Account options</a>
                <a href="/?view=login">Back to sign in</a>
              </> : <>
                <a href="/?view=create-account">Create Account</a>
                <button type="button" className="auth-link-button" data-recovery="forgot-password" onClick={event=>openRecovery(event,'forgot-password')}>Forgot Password</button>
                <button type="button" className="auth-link-button" data-recovery="forgot-username" onClick={event=>openRecovery(event,'forgot-username')}>Forgot Username</button>
              </>}
            </div>
          </form>}
          <section className="login-report" aria-label="Public emergency reporting">
            <div><h3>Public reporting</h3><p>Submit or track a simulated report as a guest.</p></div>
            <a className="secondary" href="/?view=report"><Siren size={16}/>Report Emergency</a>
            <p className="login-emergency-note">Academic simulation only. For a real emergency in India, call <a href="tel:112">112</a>.</p>
          </section>
        </div>
    </section>
  </main>;
}
