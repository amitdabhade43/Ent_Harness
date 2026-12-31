import React, { useState } from "react";
import ReactDOM from "react-dom/client";

const sections = [
  ["overview", "Overview", "Platform"], ["users", "Users & sessions", "Identity"],
  ["roles", "Roles & permissions", "Identity"], ["tools", "Tool catalog", "Governance"],
  ["integrations", "Integrations", "Governance"], ["policies", "Policies", "Governance"],
  ["approvals", "Approvals", "Operations"], ["tasks", "Tasks & workflows", "Operations"],
  ["audit", "Audit & evidence", "Governance"], ["reports", "Reports & compliance", "Governance"],
  ["settings", "Platform settings", "Platform"],
] as const;

function App() {
  const [active, setActive] = useState("overview");
  const current = sections.find(([id]) => id === active)!;
  const groups = [...new Set(sections.map((item) => item[2]))];
  return <div className="shell">
    <style>{`
      *{box-sizing:border-box}body{margin:0;background:#0b1120;color:#e5e7eb;font-family:Inter,system-ui,sans-serif}
      .shell{min-height:100vh;display:grid;grid-template-columns:250px 1fr}.side{background:#0f172a;border-right:1px solid #263247;padding:24px 15px;display:flex;flex-direction:column;gap:13px}
      .brand{display:flex;gap:11px;align-items:center;padding:3px 8px 24px}.logo{width:40px;height:40px;border-radius:11px;background:#1d4ed8;display:grid;place-items:center;font-weight:800}
      .brand b,.brand small{display:block}.brand small{color:#94a3b8;font-size:11px;margin-top:3px}.cap{font-size:10px;letter-spacing:.13em;color:#8192aa;font-weight:700;padding:0 9px}
      .group{color:#73839a;font-size:10px;text-transform:uppercase;letter-spacing:.1em;padding:9px 9px 3px}.nav{background:none;border:0;color:#acb9cc;text-align:left;padding:9px 10px;border-radius:7px;cursor:pointer;font-size:13px;width:100%}
      .nav:hover{background:#18253a}.nav.active{background:#1d3151;color:white}.sidefoot{margin-top:auto;color:#94a3b8;font-size:11px;border-top:1px solid #263247;padding:16px 8px}
      main{padding:34px clamp(20px,4vw,60px);max-width:1500px;width:100%;margin:auto}.top{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #263247;padding-bottom:22px;margin-bottom:25px}
      h1{font-size:25px;margin:7px 0 0}.env,.tag{border:1px solid #365276;color:#93c5fd;border-radius:5px;padding:6px 9px;font-size:10px;font-weight:700;letter-spacing:.08em}
      .welcome,.panel,.metric{background:#111c30;border:1px solid #26364e;border-radius:12px}.welcome{padding:27px;display:flex;justify-content:space-between;align-items:center;min-height:180px}
      h2{font-size:24px;margin:10px 0}.welcome p,.panel p{color:#9eacc1;line-height:1.65;font-size:13px;max-width:680px}.mark{width:76px;height:76px;background:#172f56;border:1px solid #31598a;border-radius:20px;display:grid;place-items:center;font-size:23px;font-weight:800}
      .grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px;margin:17px 0}.metric{padding:18px}.metric span,.metric small{display:block;color:#9eacc1;font-size:12px}.metric strong{display:block;font-size:27px;margin:12px 0 6px}.metric small{font-size:10px}
      .panel{padding:22px;margin-top:17px}.panel h3{margin:0;font-size:16px}.milestone{border-top:1px solid #263247;padding:14px 0;display:flex;gap:13px;align-items:center}
      .num{border:1px solid #40516b;color:#94a3b8;border-radius:50%;width:28px;height:28px;display:grid;place-items:center;font-size:12px}.milestone div{flex:1}.milestone b,.milestone small{display:block}.milestone b{font-size:13px}.milestone small{color:#94a3b8;font-size:11px;margin-top:4px}
      .placeholder{min-height:230px}.placeholder h2{margin-top:13px}footer{color:#64748b;font-size:10px;margin-top:25px}
      @media(max-width:900px){.grid{grid-template-columns:repeat(2,1fr)}}@media(max-width:650px){.shell{grid-template-columns:1fr}.side{display:none}main{padding:20px 14px}.mark{display:none}.grid{grid-template-columns:1fr 1fr}}
    `}</style>
    <aside className="side"><div className="brand"><div className="logo">EH</div><div><b>Enterprise IT</b><small>Harness administration</small></div></div>
      <div className="cap">ADMINISTRATION</div>{groups.map(group => <div key={group}><div className="group">{group}</div>{sections.filter(item=>item[2]===group).map(item=><button key={item[0]} className={active===item[0]?"nav active":"nav"} onClick={()=>setActive(item[0])}>{item[1]}</button>)}</div>)}
      <div className="sidefoot">● Platform foundation · Phase 1</div>
    </aside>
    <main><header className="top"><div><div className="cap">PLATFORM OWNER CONSOLE</div><h1>{current[1]}</h1></div><span className="env">DEVELOPMENT</span></header>
      {active==="overview" ? <><section className="welcome"><div><div className="cap">CONTROL PLANE</div><h2>One place to govern enterprise IT operations.</h2><p>Manage identity, tools, integrations, policies, approvals, workflows and audit evidence from a centralized administrative surface.</p></div><div className="mark">EH</div></section>
        <section className="grid">{[["Registered tools","—","Registry arrives in Phase 4"],["Connected integrations","—","Connector framework arrives in Phase 4"],["Active tasks","—","Workflow runtime arrives in Phase 3"],["Audit events","—","Governance subsystem arrives in Phase 7"]].map(item=><article className="metric" key={item[0]}><span>{item[0]}</span><strong>{item[1]}</strong><small>{item[2]}</small></article>)}</section>
        <section className="panel"><h3>Implementation status</h3><p>The navigation is an administration shell. Unavailable modules are intentionally marked as upcoming.</p>
          {[["✓","Architecture and contracts","Phase 0 baseline committed"],["2","Platform foundation","API and administration shell"],["3","Identity and policy enforcement","Authentication, RBAC, resource scope"]].map((item,i)=><div className="milestone" key={item[0]}><span className="num">{item[0]}</span><div><b>{item[1]}</b><small>{item[2]}</small></div></div>)}
        </section></> : <section className="panel placeholder"><div className="cap">{current[2].toUpperCase()}</div><h2>{current[1]}</h2><p>This module is planned but not implemented yet. No simulated records or pretend controls are shown. Its data views and management actions will be added in the owning phase.</p><span className="tag">NOT IMPLEMENTED YET</span></section>}
      <footer>Enterprise IT Harness · Administrative UI foundation · No production controls exposed yet</footer>
    </main>
  </div>;
}

ReactDOM.createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
