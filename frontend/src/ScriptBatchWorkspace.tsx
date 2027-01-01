import React, { useCallback, useState } from "react";

type Props = { apiBase: string; accessToken: string };
type BatchItem = {
  item_id: string; device_id: number; run_as: string; approval_id: string;
  action_id: string; idempotency_key: string; status: string;
  action_summary?: string; activity_result?: string | null;
  verification_summary?: string | null; exit_code?: number | null;
  stdout_available?: boolean;
};
type Batch = { batch_id: string; script_id: number; script_name: string; status: string; items: BatchItem[] };

export default function ScriptBatchWorkspace({ apiBase, accessToken }: Props) {
  const [scriptId, setScriptId] = useState("");
  const [targets, setTargets] = useState("[]");
  const [parameters, setParameters] = useState("");
  const [taskId, setTaskId] = useState("");
  const [batch, setBatch] = useState<Batch | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const api = useCallback(async <T,>(path: string, method = "GET", body?: unknown): Promise<T> => {
    if (!path.startsWith("/api/v1/") || path.startsWith("//") || path.includes("://")) throw new Error("Invalid API path.");
    const response = await fetch(apiBase + path, {
      method, cache: "no-store",
      headers: { Authorization: "Bearer " + accessToken, ...(body === undefined ? {} : {"Content-Type":"application/json"}) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    const raw=await response.text();
    let data: unknown={};
    try { data=raw?JSON.parse(raw):{}; } catch { data={detail:raw}; }
    if(!response.ok) throw new Error(data && typeof data==="object" && "detail" in data ? String((data as {detail:unknown}).detail) : "Request failed.");
    return data as T;
  },[apiBase,accessToken]);

  const refresh=async (id?:string) => {
    const selected=id ?? batch?.batch_id;
    if(!selected) return;
    const next=await api<Batch>("/api/v1/automation/ninjaone/script-batches/"+encodeURIComponent(selected));
    setBatch(next);
  };

  const prepare=async()=>{
    setBusy(true);setError("");setNotice("");
    try{
      const targetRows=JSON.parse(targets) as unknown;
      if(!Array.isArray(targetRows))
        throw new Error("Devices must be a JSON array.");
      const parameterString=parameters.trim();
      const result=await api<Batch>("/api/v1/automation/ninjaone/script-batches/requests","POST",{
        script_id:Number(scriptId),targets:targetRows,parameters:parameterString || null,
        ...(taskId.trim()?{task_id:taskId.trim()}:{}),
      });
      setBatch(result);
      setNotice("Prepared "+result.items.length+" separate approval(s). No script has been submitted.");
    }catch(e){setError(e instanceof Error?e.message:"Could not prepare batch.");}
    finally{setBusy(false);}
  };

  const execute=async(item:BatchItem)=>{
    if(!batch)return;
    setBusy(true);setError("");setNotice("");
    try{
      const parameterString=parameters.trim();
      const result=await api<Record<string,unknown>>(
        "/api/v1/automation/ninjaone/script-batches/"+encodeURIComponent(batch.batch_id)+"/items/"+encodeURIComponent(item.item_id)+"/execute",
        "POST",{approval_id:item.approval_id,action_id:item.action_id,idempotency_key:item.idempotency_key,parameters:parameterString || null},
      );
      setNotice("Device "+item.device_id+": "+String(result.status??"unknown")+". Submission acceptance is not completion.");
      await refresh();
    }catch(e){setError(e instanceof Error?e.message:"Outcome may be unknown. Do not retry; reconcile first.");}
    finally{setBusy(false);}
  };

  const reconcile=async()=>{
    if(!batch)return;
    setBusy(true);setError("");setNotice("");
    try{
      const result=await api<Batch>("/api/v1/automation/ninjaone/script-batches/"+encodeURIComponent(batch.batch_id)+"/reconcile","POST");
      setBatch(result);
      setNotice("Activity reconciliation completed. Only a unique matching SCRIPTING activity can confirm a terminal outcome.");
    }catch(e){setError(e instanceof Error?e.message:"Could not reconcile the batch.");}
    finally{setBusy(false);}
  };

  return <section style={{display:"grid",gap:12}}>
    <div className="admin-card">
      <h2>Automation Library batch runner</h2>
      <p>Each device has its own approval and one-time submission. Only scripts already present in the NinjaOne Automation Library can run.</p>
      <label>Library script ID</label>
      <input value={scriptId} onChange={e=>setScriptId(e.target.value)} />
      <label>Devices and exact run-as options (JSON)</label>
      <textarea rows={4} value={targets} onChange={e=>setTargets(e.target.value)} />
      <label>Optional NinjaOne parameter string</label>
      <textarea rows={3} value={parameters} onChange={e=>setParameters(e.target.value)} placeholder='Leave blank for scripts without arguments' />
      <small>NinjaOne accepts a string, not a typed name/value object. Use only the selected script’s expected arguments; do not include passwords or secrets. The API rejects &amp;, |, ;, $, &gt;, &lt; and !.</small>
      <label>Optional existing task ID (reference only)</label>
      <input value={taskId} onChange={e=>setTaskId(e.target.value)} placeholder="Store an existing task reference; this does not create a task" />
      <div className="admin-actions">
        <button disabled={busy} onClick={()=>void prepare()}>Prepare per-device approvals</button>
        <button disabled={busy||!batch} onClick={()=>void refresh()}>Refresh</button>
        <button disabled={busy||!batch} onClick={()=>void reconcile()}>Reconcile Activities</button>
      </div>
      {error&&<p role="alert" style={{color:"#dc6b6b"}}>{error}</p>}
      {notice&&<p>{notice}</p>}
    </div>
    {batch&&<div className="admin-card">
      <h3>{batch.script_name} · {batch.batch_id}</h3>
      <p>Batch status: {batch.status} · {batch.items.length} device(s)</p>
      <div style={{display:"grid",gap:10}}>
        {batch.items.map(item=><article key={item.item_id} style={{border:"1px solid var(--border, #39465c)",borderRadius:8,padding:12}}>
          <div style={{display:"flex",justifyContent:"space-between",gap:8}}>
            <strong>Device {item.device_id}</strong><span>{item.status}</span>
          </div>
          <p>Run as: {item.run_as}</p>
          <p>Approval ID: <code>{item.approval_id}</code></p>
          <p>{item.verification_summary??"No activity reconciliation yet."}</p>
          <div className="admin-actions">
            <button disabled={busy||item.status!=="approved"} onClick={()=>void execute(item)}>
              {item.status==="approved"?"Submit once":item.status==="pending_approval"?"Waiting for approval":item.status==="unknown"?"Reconcile before retry":["accepted","running"].includes(item.status)?"Already submitted":item.status}
            </button>
          </div>
          <small>Exit code: unavailable · Script stdout: unavailable from the documented Activities response.</small>
        </article>)}
      </div>
    </div>}
  </section>;
}
