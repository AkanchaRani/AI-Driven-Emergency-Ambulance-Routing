import React from 'react';
import {ClipboardList} from 'lucide-react';

export function PublicQueue({reports, open}) {
  return <section className="card">
    <div className="card-head"><div><h2>Incoming public reports</h2><p>Open a report to review recommendations.</p></div><ClipboardList size={22}/></div>
    {reports===null ? <p className="empty">Loading reports…</p> : !reports.length ?
      <p className="empty">No public reports waiting for review.</p> :
      reports.map(report=><button type="button" className="dispatch-row" key={report.id} onClick={()=>open(report)}>
        <span><strong>{report.location_label || 'Reported location'}</strong>
          <small>{report.id} · {report.assistance} · {new Date(report.created_at).toLocaleString()}</small></span>
        <span className="tag">{report.status}</span>
      </button>)}
  </section>;
}
