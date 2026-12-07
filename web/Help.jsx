import React, {useEffect, useRef, useState} from 'react';
import {BookOpen, LifeBuoy, MessageCircle, Search, Send, Minus, Maximize2} from 'lucide-react';
import {api} from './Auth';

const categories = ['Dispatch','Maps and tracking','Account','Technical','Other'];
const statuses = ['Open','In progress','Resolved'];

function TicketCard({ticket, admin, reload, run, working}) {
  return <details className="ticket-item">
    <summary><strong>{ticket.subject}</strong><span className="tag">{ticket.status}</span></summary>
    <p className="detail">{ticket.category}{admin?' · '+ticket.owner:''} · {new Date(ticket.updated_at).toLocaleString()}</p>
    <p className="plain-text">{ticket.description}</p>
    {ticket.reply && <p className="ticket-reply plain-text"><strong>Support response</strong><br/>{ticket.reply}</p>}
    {admin && <form className="ticket-response" onSubmit={event=>{
      event.preventDefault();
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      run(async()=>{await api('/help/tickets/'+ticket.id,'PATCH',fields);await reload();},'Response saved.');
    }}>
      <label className="field">Ticket status<select name="status" defaultValue={ticket.status}>{statuses.map(value=>
        <option key={value}>{value}</option>)}</select></label>
      <label className="field">Response<textarea name="reply" defaultValue={ticket.reply} required maxLength={2000} rows={3}/></label>
      <button className="secondary" disabled={working}>Save response</button>
    </form>}
  </details>;
}

export function HelpCenter({admin, run, onError, working, openAssistant}) {
  const [guides,setGuides] = useState(null);
  const [tickets,setTickets] = useState(null);
  const [query,setQuery] = useState('');
  const [category,setCategory] = useState('');
  const reload = async()=>setTickets(await api('/help/tickets'));
  useEffect(()=>{
    let mounted = true;
    Promise.all([api('/help/articles'),api('/help/tickets')]).then(([articles,existing])=>{
      if (mounted) {setGuides(articles);setTickets(existing);}
    }).catch(error=>{if (mounted) onError(error);});
    return ()=>{mounted=false;};
  },[onError]);
  const normalized = query.trim().toLowerCase().split(/\s+/);
  const shown = (guides ?? []).filter(g=>(!category || g.category===category) &&
    normalized.every(term=>(g.category+' '+g.question+' '+g.answer).toLowerCase().split(/[^\p{L}\p{N}\p{M}]+/u).some(word=>word.startsWith(term))));
  return <div className="help-layout">
    <section className="card help-guides">
      <div className="card-head"><div><h2>Guides and FAQs</h2><p>Find instructions for your workspace.</p></div>
        <button className="secondary" onClick={openAssistant}><MessageCircle size={16}/>Ask the assistant</button>
      </div>
      <div className="panel-body">
        <label className="field"><span><Search size={15}/>Search help</span><input type="search" value={query} onChange={event=>setQuery(event.target.value)} placeholder="Search ETA, login, routes…"/></label>
        <div className="help-chips" aria-label="Guide categories">
          {['',...new Set((guides ?? []).map(g=>g.category))].map(value=><button className="secondary" type="button"
            key={value} aria-pressed={category===value} onClick={()=>setCategory(value)}>{value || 'All topics'}</button>)}
        </div>
        {guides===null ? <p role="status">Loading guides…</p> : !shown.length ? <p>No matching guides.</p> :
          shown.map(g=><details key={g.id} className="help-article">
            <summary><span className="detail">{g.category}</span><strong>{g.question}</strong></summary>
            <p>{g.answer}</p>
          </details>)}
      </div>
    </section>
    <div className="help-ticket-column">
      <section className="card">
        <div className="card-head"><div><h2>Contact support</h2><p>Keep patient details out of tickets.</p></div><LifeBuoy size={22}/></div>
        <form className="panel-body" onSubmit={event=>{
          event.preventDefault();
          const form = event.currentTarget;
          const fields = Object.fromEntries(new FormData(form));
          run(async()=>{await api('/help/tickets','POST',fields);form.reset();await reload();},'Support ticket submitted.');
        }}>
          <label className="field">Category<select name="category">{categories.map(value=><option key={value}>{value}</option>)}</select></label>
          <label className="field">Subject<input name="subject" required maxLength={120}/></label>
          <label className="field">Description<textarea name="description" rows={4} required maxLength={2000}/></label>
          <button className="primary wide" disabled={working}>Submit ticket</button>
        </form>
      </section>
      <section className="card">
        <div className="card-head"><h2>{admin?'Support queue':'My tickets'}</h2>
          <button className="secondary" disabled={working} onClick={()=>run(reload)}>Refresh tickets</button></div>
        <div className="panel-body">
          {tickets===null ? <p role="status">Loading tickets…</p> : !tickets.length ? <p>No tickets yet.</p> :
            tickets.map(ticket=><TicketCard key={ticket.id+ticket.updated_at} {...{ticket,admin,reload,run,working}}/>)}
        </div>
      </section>
    </div>
  </div>;
}

const questions = [
  {topic:'start',question:'How do I use my dashboard?'},
  {topic:'maps',question:'What does ETA mean?'},
  {topic:'security',question:'Approval kaise milta hai?'},
  {topic:'dispatch',question:'How do I create an incident?'},
];

export function Assistant({open,setOpen,onHelp,canDispatch,mission,onError,dock,publicUser=false,guest=false}) {
  const [messages,setMessages] = useState([]);
  const [question,setQuestion] = useState('');
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [context,setContext] = useState({selection:undefined,value:{}});
  const [configured,setConfigured] = useState(null);
  const [mode,setMode] = useState(null);
  const [large,setLarge] = useState(false);
  const [language,setLanguage] = useState('auto');
  const thread = useRef(null);
  const stick = useRef(true);
  const close = useRef(null);
  const launcher = useRef(null);
  useEffect(()=>{if (open) close.current?.focus();},[open]);
  useEffect(()=>{
    if(open && thread.current && stick.current) thread.current.scrollTop=thread.current.scrollHeight;
  },[messages,busy,open,error]);
  useEffect(()=>{
    api(guest?'/help/public/status':'/help/status').then(result=>setConfigured(result.configured)).catch(()=>setMode('unknown'));
  },[guest]);
  function dismiss() {setOpen(false);requestAnimationFrame(()=>launcher.current?.focus());}
  async function send(input) {
    if (busy || !input.question.trim()) return;
    stick.current=true;
    setMessages(previous=>[...previous,{type:'user',text:input.question}]);
    setQuestion('');
    setError('');
    setBusy(true);
    try {
      const selection = mission?.id;
      const prior = !input.topic && context.selection===selection ? context.value : {};
      const result = await api(guest?'/help/public/chat':'/help/chat','POST',{
        ...prior, selected_incident_id:input.topic ? undefined : mission?.id, language, ...input
      });
      if (result.incident_id || result.report_id || result.topic) {
        setContext({selection,value:{context_incident_id:result.incident_id,context_report_id:result.report_id,
          topic:result.topic,turn:result.turn,previous_language:result.language}});
      } else setContext({selection,value:{}});
      if (result.source==='gemini') setMode('gemini');
      else if (result.fallback_reason) setMode('offline');
      setMessages(previous=>[...previous,{type:'assistant',text:result.answer,
        source:result.source, label:result.source_label,fallback:result.fallback_reason}]);
    } catch (err) {
      if (err.status===401 && onError) onError(err);
      else setError(err.message);
    } finally {setBusy(false);}
  }
  return <>
    {open && <section className={'assistant-panel card'+(dock?' assistant-docked':'')+(large?' assistant-large':'')} aria-label="AI Assistant" onKeyDown={event=>{if(event.key==='Escape') dismiss();}}>
      <div className="assistant-header"><div><h2>PulseRoute Assistant</h2><p className="assistant-mode" role="status">{mode==='gemini'?'Gemini Connected':mode==='offline' || configured===false?'Offline Help Mode':mode==='unknown'?'Assistant connection unavailable':configured?'Gemini configured · awaiting first reply':'Checking assistant mode…'}</p></div>
        <div className="assistant-actions">
          <button className="icon-button" aria-label="Resize assistant" aria-pressed={large} onClick={()=>setLarge(!large)}><Maximize2 size={15}/></button>
          <button ref={close} className="icon-button" aria-label="Minimize assistant" onClick={dismiss}><Minus size={17}/></button>
        </div>
      </div>
      <div ref={thread} className="assistant-thread" aria-live="polite" role="log" onScroll={event=>{
        const list=event.currentTarget;
        stick.current=list.scrollHeight-list.scrollTop-list.clientHeight<48;
      }}>
        {!messages.length && <div className="assistant-welcome"><p>{publicUser?'Ask about simulated reporting in English or Hindi/Hinglish. Never share contact details, patient information or tracking codes. For real emergencies in India, call 112.':'Ask about your workspace in English or Hindi/Hinglish. Keep patient details out of chat.'}</p>
          <div className="help-chips">{(publicUser?[{topic:'public-report',question:'How do I submit or track a public report?'},{topic:'public-location',question:'How do I select the accident location?'},{topic:'public-account',question:'How do I create a public account?'}]:questions.filter(item=>canDispatch || item.topic!=='dispatch')).map(item=>
            <button className="secondary" key={item.topic} disabled={busy} onClick={()=>send(item)}>{item.question}</button>)}</div></div>}
        {messages.map((item,index)=><div key={index} className={'chat-message '+item.type}>
          <div>{item.text}</div>
          {item.type==='assistant' && <small>{item.source==='gemini'?'Gemini · ':item.fallback?'Offline Help Mode · ':''}
            {item.label || 'PulseRoute project help'}</small>}
        </div>)}
        {busy && <p role="status" className="chat-status">Preparing an answer…</p>}
        {error && <p role="alert" className="chat-status">{error} <button className="link-button" onClick={onHelp}>{publicUser?"Track a report":"Open Help Center"}</button></p>}

      </div>
      <div className="assistant-tools">
        <button className="link-button" onClick={onHelp}><BookOpen size={14}/>{publicUser?'Track a report':'Help Center'}</button>
        {mission && <button className="link-button" disabled={busy} onClick={()=>send({
          question:'Explain selected incident',incident_id:mission.id})}>Explain incident</button>}
        <select aria-label="Answer language" value={language} onChange={event=>setLanguage(event.target.value)}>
          <option value="auto">Auto</option><option value="en">English</option><option value="hi">Hindi / Hinglish</option>
        </select>
      </div>
      <form className="assistant-input" onSubmit={event=>{event.preventDefault();send({question});}}>
        <input aria-label="Ask about PulseRoute" placeholder="Ask about PulseRoute…" maxLength={500} value={question} onChange={event=>setQuestion(event.target.value)}/>
        <button className="primary" aria-label="Send question" disabled={busy || !question.trim()}><Send size={16}/></button>
      </form>
    </section>}
    <button ref={launcher} className="primary assistant-launch" aria-expanded={open}
      onClick={()=>open?dismiss():setOpen(true)}><MessageCircle size={19}/>AI Assistant</button>
  </>;
}
