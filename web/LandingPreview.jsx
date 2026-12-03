import React from 'react';
import {Activity, Ambulance, ArrowRight, Building2, ClipboardList, MapPin, Navigation, Phone, Radio, Route, ScanText} from 'lucide-react';
import './LandingPreview.css';

const steps = [
  [MapPin, 'Report an incident', 'Share the location and describe the scenario.'],
  [ClipboardList, 'Operator review', 'An operator checks the report and chooses a simulated assignment.'],
  [Ambulance, 'Simulated dispatch', 'Assigned personnel accept the mission and start the journey.'],
  [Navigation, 'Track progress', 'Follow status updates with your private tracking code.'],
];

const features = [
  [Route, 'Intelligent routing', 'Compare routes and estimated travel times using mapped roads when available.'],
  [Building2, 'Hospital discovery', 'Explore nearby mapped hospitals. Treatment availability requires independent confirmation.'],
  [ScanText, 'AI-assisted assessment', 'Review extracted observations and an academic severity estimate when inputs are confirmed.'],
  [Radio, 'Simulated ambulance tracking', 'See the simulated position and journey stage as personnel progress the mission.'],
];

export default function LandingPreview({sessionNotice}) {
  return <main className="lp">
    <header className="lp-header lp-wrap">
      <a className="lp-brand" href="/"><span className="lp-brand-icon"><Activity size={22}/></span><span>PulseRoute<small>Emergency Dispatch</small></span></a>
      <nav aria-label="Landing preview">
        <a className="lp-nav-overview" href="#lp-how">How It Works</a>
        <a href="/?view=track">Track Report</a>
        <a href="/?view=login">Sign In</a>
      </nav>
    </header>
    <aside className="lp-notice">
      <div className="lp-wrap"><Phone size={17} aria-hidden="true"/><span><strong>Real emergency in India? <a href="tel:112">Call 112.</a></strong> PulseRoute is an academic simulation and cannot contact emergency services.</span></div>
    </aside>
    <div className="lp-wrap">{sessionNotice}</div>
    <section className="lp-hero">
      <div className="lp-wrap lp-hero-inner">
        <div className="lp-copy">
          <p className="lp-kicker"><Radio size={15}/> Emergency dispatch simulation</p>
          <h1>From first report<br/> to <em>hospital arrival.</em></h1>
          <p>Submit an emergency scenario, follow operator review, and track a simulated ambulance journey.</p>
          <div className="lp-actions">
            <a className="lp-primary" href="/?view=report">Report Emergency <ArrowRight size={18}/></a>
            <a className="lp-secondary" href="/?view=track">Track Report</a>
            <a className="lp-account" href="/?view=create-account">Create Account</a>
          </div>
        </div>
      </div>
    </section>
    <section className="lp-wrap lp-workflow" aria-labelledby="lp-how">
      <h2 id="lp-how">How PulseRoute works</h2>
      <ol>
        {steps.map(([Icon,title,description],index)=><li key={title}>
          <span className="lp-step-icon"><Icon size={21}/><span>{index+1}</span></span>
          <div><strong>{title}</strong><p>{description}</p></div>
        </li>)}
      </ol>
    </section>
    <section className="lp-showcase" aria-labelledby="lp-features">
      <div className="lp-wrap lp-showcase-inner">
        <div>
          <h2 id="lp-features">Tools for simulated dispatch</h2>
          <ul className="lp-feature-list">
            {features.map(([Icon,title,description])=><li key={title}><Icon size={22}/><div><strong>{title}</strong><p>{description}</p></div></li>)}
          </ul>
        </div>
        <figure className="lp-journey">
          <figcaption><strong>From incident to hospital</strong><span>Illustrative simulated journey</span></figcaption>
          <ol>
            <li><span><MapPin size={23}/></span><strong>Incident location</strong><small>Personnel confirm pickup</small></li>
            <li><span><Ambulance size={23}/></span><strong>Hospital journey</strong><small>Simulated route and ETA</small></li>
            <li><span><Building2 size={23}/></span><strong>Selected hospital</strong><small>Personnel confirm arrival</small></li>
          </ol>
          <a href="/?view=track">Open private tracking <ArrowRight size={16}/></a>
        </figure>
      </div>
    </section>
    <footer className="lp-wrap lp-footer">
      <section><h2>About PulseRoute</h2><p>An academic prototype for emergency reporting, operator review, and simulated ambulance routing.</p></section>
      <section id="lp-help"><h2>Help Center</h2>
        <details><summary>Where is my tracking code?</summary><p>Find it on the submission confirmation or in My Reports when signed in.</p></details>
        <details><summary>Where can staff get help?</summary><p><a href="/?view=login">Sign in</a> and open Help Center from the workspace navigation.</p></details>
      </section>
      <section><h2>Academic simulation</h2><p>PulseRoute cannot contact emergency services. For a real emergency in India, <a href="tel:112">call 112</a>.</p></section>
    </footer>
  </main>;
}
