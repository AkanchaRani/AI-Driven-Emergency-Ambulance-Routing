import LandingPreview from './LandingPreview';
import React, {useEffect, useState} from 'react';
import {Activity, ArrowRight, ShieldCheck, Siren, UserRound} from 'lucide-react';

export async function api(path, method='GET', body, signal) {
  const response = await fetch('/api'+path, {
    method, signal, headers:body ? {'Content-Type':'application/json'} : {}, body:JSON.stringify(body)
  });
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string' ? data.detail : 'Check the inputs and try again.');
    error.status = response.status;
    throw error;
  }
  return data;
}

export function Brand() {
  return <div className="brand"><div className="brand-icon"><Activity size={23}/></div>
    <div><strong>PulseRoute</strong><small>EMERGENCY DISPATCH</small></div></div>;
}

function currentView() {
  const view = new URLSearchParams(window.location.search).get('view');
  if (view==='public-home') return 'report';
  if (view==='login') return 'signin';
  return ['report','track','public-account','my-reports','create-account','staff-register','public-register','landing-preview'].includes(view) ? view : 'home';
}

export function Session({Dashboard, Portal}) {
  const [user,setUser] = useState(undefined);
  const [error,setError] = useState('');
  const [mode,setMode] = useState(currentView);
  const registration = mode==='staff-register' || mode==='public-register';
  const [notice,setNotice] = useState('');
  const [busy,setBusy] = useState(false);
  useEffect(()=>{
    api('/auth/me').then(setUser).catch(err=>{
      if (err.status !== 401) setError(err.message);
      setUser(null);
    });
  },[]);

  useEffect(()=>{
    if (user?.role==='public' && !['report','track','public-account','my-reports','landing-preview'].includes(mode)) {
      window.history.replaceState(null,'','/?view=report');
      setMode('report');
    }
  },[user,mode]);

  async function signIn(event) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError('');
    setNotice('');
    try {
      if (registration) {
        const result = await api(mode==='public-register'?'/public/register':'/auth/register','POST',fields);
        setNotice(result.message);
        window.history.replaceState(null,'','/?view=login');
        setMode('signin');
      } else {
        setUser(await api('/auth/login','POST',fields));
      }
    }
    catch (err) {setError(err.message);}
    finally {setBusy(false);}
  }

  useEffect(()=>{
    const sync=()=>setMode(currentView());
    window.addEventListener('popstate',sync);
    return ()=>window.removeEventListener('popstate',sync);
  },[]);
  if (mode==='landing-preview' || (mode==='home' && user===null)) return <LandingPreview/>;
  if (user !== undefined && (['report','track','public-account','my-reports'].includes(mode) || user?.role==='public')) return <Portal view={mode==='signin'?'report':mode} onNavigate={next=>{window.history.pushState(null,'','/?view='+next);setMode(next);window.scrollTo(0,0);}}
    user={user?.role==='public' ? user : null} staffSignedIn={Boolean(user && user.role!=='public')}
    onSignOut={async()=>{
      try {
        await api('/auth/logout','POST');
        window.history.replaceState(null,'','/?view=report');
        setMode('report');
        setError('');
        setUser(null);
      } catch (err) {setError(err.message);}
    }} sessionError={error}/>;
  if (user) return <Dashboard user={user} onSignedOut={message=>{
    window.history.replaceState(null,'','/?view=login');
    setMode('signin');setNotice(message ?? '');setError('');setUser(null);
  }}/>;
  return <main className="login-screen">
    <section className="login-intro">
      <Brand/>
      <div><ShieldCheck size={36} strokeWidth={1.5}/><h1>Emergency dispatch simulation</h1>
        <p>Coordinate emergency responses, optimize ambulance routes, and connect patients with suitable hospitals across multiple cities.</p></div>

    </section>
    <section className="login-content">
      {user === undefined ? <p role="status">Checking your session…</p> :
        <div className="login-entry">
          {mode==='create-account' ? <section className="login-form" aria-labelledby="account-options-title">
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
                <div><strong>Request Staff Access</strong><small>An administrator reviews your request and assigns access.</small></div>
                <ArrowRight size={16} aria-hidden="true"/>
              </a>
            </div>
            <div className="login-links"><a href="/?view=login">Back to sign in</a></div>
          </section> : <form className="login-form" onSubmit={signIn} key={mode}>
            <h2>{mode==='public-register'?'Create public account':registration?'Request staff access':'Sign in'}</h2>
            <p>{mode==='public-register'?'Track your simulated reports in one place.':registration?'Request access from your dispatch administrator.':'Use your PulseRoute account to open your workspace.'}</p>
            {notice && <div className="success" role="status">{notice}</div>}
            {error && <div className="error" role="alert">{error}</div>}
            <label className="field">Username<input name="username" autoComplete="username" required maxLength={64}/></label>
            <label className="field">Password<input name="password" type="password" autoComplete={registration?"new-password":"current-password"} minLength={registration?12:1} required maxLength={256}/></label>
            <button className="primary wide" disabled={busy}>{busy?'Please wait…':mode==='public-register'?'Create public account':registration?'Request access':'Sign in'}<ArrowRight size={16}/></button>
            <div className="login-links">
              {registration ? <>
                <a href="/?view=create-account">Account options</a>
                <a href="/?view=login">Back to sign in</a>
              </> : <a href="/?view=create-account">Create Account</a>}
            </div>
          </form>}
          <section className="login-report" aria-label="Public emergency reporting">
            <div><h3>Public reporting</h3><p>Submit or track a simulated report as a guest.</p></div>
            <a className="secondary" href="/?view=report"><Siren size={16}/>Report Emergency</a>
            <p className="login-emergency-note">Academic simulation only. For a real emergency in India, call <a href="tel:112">112</a>.</p>
          </section>
        </div>}
    </section>
  </main>;
}
