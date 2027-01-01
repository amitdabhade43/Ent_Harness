import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

type Props = { apiBase: string; accessToken: string; principalRoles: string[]; principalType: string };
type AguiEvent = { sequence: number; event_id: string; event: Record<string, unknown> };
type EvidenceColumn = { key: string; label: string };
type EvidenceValue = {
  title?: string; sourceToolId?: string; columns?: EvidenceColumn[];
  rows?: Record<string, string | number | boolean | null>[];
  totalCount?: number; displayedCount?: number; complete?: boolean; evidenceRef?: string | null;
};
type CustomItem = { name: string; value: Record<string, unknown> };

const samplePlan = {
  objective: "Read a bounded inventory view and return evidence.",
  timeout_seconds: 45,
  children: [{
    specialist_id: "inventory",
    instruction: "Read device inventory using the configured read-only tool and return evidence.",
    tool_calls: [{ tool_id: "ninjaone.devices.list", payload: {} }],
    parallel: false,
  }],
};

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : {};
}
function newTaskId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return "task-" + Date.now() + "-" + Math.random().toString(36).slice(2, 10);
}
function showTime(value: unknown): string {
  return typeof value === "number" && value > 0 ? new Date(value).toLocaleTimeString() : "—";
}

export default function AguiExecutionWorkspace({ apiBase, accessToken }: Props) {
  const [taskId, setTaskId] = useState(newTaskId);
  const [planText, setPlanText] = useState(JSON.stringify(samplePlan, null, 2));
  const [events, setEvents] = useState<AguiEvent[]>([]);
  const [runStatus, setRunStatus] = useState("not started");
  const [runId, setRunId] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [lastSequence, setLastSequence] = useState(0);
  const [taskResult, setTaskResult] = useState<Record<string, unknown> | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const streamingRef = useRef(false);
  const cursorRef = useRef(0);
  const mountedRef = useRef(true);

  const api = useCallback(async <T,>(path: string, method = "GET", body?: unknown): Promise<T> => {
    if (!path.startsWith("/api/v1/") || path.startsWith("//") || path.includes("://")) {
      throw new Error("Execution Studio requests must remain within the versioned API.");
    }
    const response = await fetch(apiBase + path, {
      method,
      headers: {
        Authorization: "Bearer " + accessToken,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      cache: "no-store",
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    const raw = await response.text();
    let parsed: unknown = {};
    try { parsed = raw ? JSON.parse(raw) : {}; } catch { parsed = { detail: raw }; }
    if (!response.ok) {
      const detail = typeof parsed === "object" && parsed !== null && "detail" in parsed
        ? String((parsed as { detail: unknown }).detail) : "Request failed with HTTP " + response.status;
      throw new Error(detail);
    }
    return parsed as T;
  }, [apiBase, accessToken]);

  const stopStream = useCallback(() => {
    streamingRef.current = false;
    controllerRef.current?.abort();
    controllerRef.current = null;
    if (mountedRef.current) setStreaming(false);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      streamingRef.current = false;
      controllerRef.current?.abort();
    };
  }, []);

  const addEvent = useCallback((event: AguiEvent) => {
    if (!Number.isFinite(event.sequence) || event.sequence <= cursorRef.current) return;
    cursorRef.current = event.sequence;
    setLastSequence(event.sequence);
    setEvents((current) => {
      if (current.some((item) => item.sequence === event.sequence)) return current;
      return [...current, event].slice(-500);
    });
    if (event.event.type === "RUN_STARTED") {
      setRunStatus("running");
      if (typeof event.event.runId === "string") setRunId(event.event.runId);
    }
    if (event.event.type === "RUN_FINISHED") setRunStatus("completed");
    if (event.event.type === "RUN_ERROR") setRunStatus("failed");
    if (event.event.type === "CUSTOM" && event.event.name === "harness.task.queued") setRunStatus("queued");
  }, []);

  const consumeSseBlock = useCallback((block: string) => {
    let id = "";
    let data = "";
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("id:")) id = line.slice(3).trim();
      else if (line.startsWith("data:")) data += line.slice(5).trim();
    }
    if (!id || !data || !/^\d+$/.test(id)) return;
    try {
      addEvent({ sequence: Number(id), event_id: "sse-" + id, event: JSON.parse(data) as Record<string, unknown> });
    } catch {
      setError("The event stream returned an invalid event envelope.");
      stopStream();
    }
  }, [addEvent, stopStream]);

  const followStream = useCallback(async (selectedTaskId: string) => {
    streamingRef.current = true;
    setStreaming(true);
    setError("");
    while (streamingRef.current) {
      const controller = new AbortController();
      controllerRef.current = controller;
      try {
        const url = apiBase + "/api/v1/agui/tasks/" + encodeURIComponent(selectedTaskId)
          + "/stream?after_seq=" + cursorRef.current + "&idle_timeout_seconds=20&max_events=200";
        const response = await fetch(url, {
          headers: { Authorization: "Bearer " + accessToken },
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok || !response.body) {
          const raw = await response.text();
          throw new Error(raw || "Event stream failed with HTTP " + response.status);
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (streamingRef.current) {
          const result = await reader.read();
          if (result.done) break;
          buffer += decoder.decode(result.value, { stream: true }).replace(/\r\n/g, "\n");
          let boundary = buffer.indexOf("\n\n");
          while (boundary >= 0) {
            const block = buffer.slice(0, boundary);
            buffer = buffer.slice(boundary + 2);
            if (block.trim() && !block.startsWith(":")) consumeSseBlock(block);
            boundary = buffer.indexOf("\n\n");
          }
        }
        try { await reader.cancel(); } catch { /* response already closed */ }
      } catch (cause) {
        if (!streamingRef.current || (cause instanceof DOMException && cause.name === "AbortError")) break;
        setError(cause instanceof Error ? cause.message : "The event stream disconnected.");
        streamingRef.current = false;
        break;
      } finally {
        if (controllerRef.current === controller) controllerRef.current = null;
      }
      if (streamingRef.current) await new Promise((resolve) => setTimeout(resolve, 700));
    }
    if (mountedRef.current) setStreaming(false);
  }, [accessToken, apiBase, consumeSseBlock]);

  const replay = useCallback(async (selectedTaskId = taskId) => {
    setBusy(true);
    setError("");
    try {
      let cursor = 0;
      const all: AguiEvent[] = [];
      for (let page = 0; page < 5; page += 1) {
        const result = await api<{ last_sequence: number; items: AguiEvent[] }>(
          "/api/v1/agui/tasks/" + encodeURIComponent(selectedTaskId) + "/events?after_seq=" + cursor + "&limit=200",
        );
        all.push(...(Array.isArray(result.items) ? result.items : []));
        const last = all.length ? all[all.length - 1].sequence : cursor;
        if (!result.items?.length || last >= result.last_sequence || last <= cursor) break;
        cursor = last;
      }
      setEvents(all.slice(-500));
      const last = all.length ? all[all.length - 1].sequence : 0;
      cursorRef.current = last;
      setLastSequence(last);
      setNotice("Loaded " + all.length + " event(s) through sequence " + last + ".");
      if (all.some((item) => item.event.type === "RUN_FINISHED")) setRunStatus("completed");
      else if (all.some((item) => item.event.type === "RUN_ERROR")) setRunStatus("failed");
      else if (all.some((item) => item.event.type === "RUN_STARTED")) setRunStatus("running");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not replay this task.");
    } finally {
      setBusy(false);
    }
  }, [api, taskId]);

  const startTask = async () => {
    setError("");
    setNotice("");
    setBusy(true);
    stopStream();
    try {
      const plan = JSON.parse(planText) as unknown;
      if (!plan || typeof plan !== "object" || Array.isArray(plan)) throw new Error("The specialist plan must be a JSON object.");
      setEvents([]);
      cursorRef.current = 0;
      setLastSequence(0);
      setTaskResult(null);
      setRunId("");
      setRunStatus("starting");
      const result = await api<Record<string, unknown>>(
        "/api/v1/specialists/tasks/" + encodeURIComponent(taskId) + "/start",
        "POST", plan,
      );
      setTaskResult(result);
      setRunId(String(result.run_id ?? ""));
      setRunStatus(String(result.status ?? "queued"));
      setNotice("Task queued. Connecting to the live event stream.");
      void followStream(taskId);
    } catch (cause) {
      setRunStatus("failed");
      setError(cause instanceof Error ? cause.message : "The specialist task could not start.");
    } finally {
      setBusy(false);
    }
  };

  const startStreaming = () => {
    if (!streamingRef.current) void followStream(taskId);
  };
  const newTask = () => {
    stopStream();
    setTaskId(newTaskId());
    setEvents([]);
    setLastSequence(0);
    cursorRef.current = 0;
    setRunId("");
    setRunStatus("not started");
    setTaskResult(null);
    setError("");
    setNotice("");
  };

  const eventCounts = useMemo(() => {
    const counts = { tools: 0, tables: 0, specialists: 0, approvals: 0, performance: 0 };
    for (const item of events) {
      if (item.event.type === "TOOL_CALL_START") counts.tools += 1;
      if (item.event.type === "CUSTOM") {
        const name = String(item.event.name ?? "");
        if (name === "harness.evidence.table") counts.tables += 1;
        if (name === "harness.specialist.status") counts.specialists += 1;
        if (name.startsWith("harness.approval.")) counts.approvals += 1;
        if (name.startsWith("harness.performance.")) counts.performance += 1;
      }
    }
    return counts;
  }, [events]);

  const specialistCards = events
    .filter((item) => item.event.type === "CUSTOM" && item.event.name === "harness.specialist.status")
    .map((item) => record(item.event.value));
  const evidenceCards = events
    .filter((item) => item.event.type === "CUSTOM" && item.event.name === "harness.evidence.table")
    .map((item) => record(item.event.value) as EvidenceValue);
  const approvalCards: CustomItem[] = events
    .filter((item) => item.event.type === "CUSTOM" && String(item.event.name).startsWith("harness.approval."))
    .map((item) => ({ name: String(item.event.name), value: record(item.event.value) }));
  const performanceCards = events
    .filter((item) => item.event.type === "CUSTOM" && String(item.event.name).startsWith("harness.performance."))
    .map((item) => ({ name: String(item.event.name), value: record(item.event.value) }));

  return <div className="agui-root">
    <style>{".agui-root{display:grid;gap:14px;color:#e5e7eb}.agui-card{background:#111c30;border:1px solid #26364e;border-radius:11px;padding:17px}.agui-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.agui-card h2{font-size:16px;margin:0 0 7px}.agui-card p{font-size:12px;color:#9eacc1;line-height:1.55;margin:0 0 14px}.agui-label{font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:#8ea0b8;font-weight:700}.agui-input,.agui-textarea{width:100%;background:#0b1425;border:1px solid #34445d;color:#e5e7eb;border-radius:7px;padding:10px;font-size:12px}.agui-textarea{min-height:225px;resize:vertical;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px;line-height:1.5}.agui-actions{display:flex;gap:8px;flex-wrap:wrap}.agui-button{background:#2563eb;border:0;border-radius:7px;color:white;padding:9px 13px;font-size:12px;font-weight:650;cursor:pointer}.agui-button.secondary{background:#243248}.agui-button:disabled{opacity:.5;cursor:not-allowed}.agui-metrics{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:9px}.agui-metric{background:#0c1728;border:1px solid #26364e;border-radius:8px;padding:12px}.agui-metric span{display:block;font-size:10px;color:#8ea0b8}.agui-metric strong{display:block;font-size:16px;margin-top:6px}.agui-status{font-size:11px;color:#93c5fd}.agui-error{color:#fca5a5;font-size:12px}.agui-list{display:grid;gap:8px}.agui-item{border:1px solid #2b3b54;background:#0d192b;border-radius:8px;padding:11px}.agui-item-head{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px}.agui-muted{color:#91a0b5;font-size:10px;margin-top:5px}.agui-table{width:100%;border-collapse:collapse;margin-top:9px;font-size:11px}.agui-table th,.agui-table td{padding:7px 8px;border-bottom:1px solid #2b3b54;text-align:left;vertical-align:top}.agui-table th{color:#8ea0b8;font-size:10px;text-transform:uppercase;letter-spacing:.04em}.agui-scroll{overflow:auto}.agui-code{font-family:ui-monospace,monospace;overflow-wrap:anywhere}@media(max-width:850px){.agui-metrics{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:540px){.agui-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}"}</style>
    <section className="agui-card">
      <div className="agui-head">
        <div><div className="agui-label">Agent execution</div><h2>Execution Studio</h2></div>
        <div className="agui-actions">
          <button className="agui-button secondary" onClick={newTask} disabled={busy || streaming}>New task</button>
          <button className="agui-button secondary" onClick={() => void replay()} disabled={busy}>Replay events</button>
        </div>
      </div>
      <p>Start a bounded specialist plan and inspect live, replayable execution activity, verified evidence and performance. Specialist writes are not enabled by this workspace.</p>
      <div className="agui-label">Task ID</div>
      <input className="agui-input" style={{margin:"6px 0 12px"}} value={taskId} onChange={(event) => setTaskId(event.target.value)} disabled={busy || streaming} />
      <div className="agui-label">Specialist plan (JSON)</div>
      <textarea className="agui-textarea" style={{marginTop:6}} spellCheck={false} value={planText} onChange={(event) => setPlanText(event.target.value)} disabled={busy || streaming} />
      <div className="agui-actions" style={{marginTop:11}}>
        <button className="agui-button" onClick={() => void startTask()} disabled={busy || streaming || !taskId.trim()}>{busy ? "Starting…" : "Start specialist task"}</button>
        <button className="agui-button secondary" onClick={startStreaming} disabled={streaming || !taskId.trim()}>Connect event stream</button>
        <button className="agui-button secondary" onClick={stopStream} disabled={!streaming}>Stop stream</button>
        <span className="agui-status">{streaming ? "● Live stream connected" : "Stream disconnected"} · sequence {lastSequence}</span>
      </div>
      {error && <div className="agui-error" style={{marginTop:10}}>{error}</div>}
      {notice && <div className="agui-status" style={{marginTop:10}}>{notice}</div>}
    </section>

    <section className="agui-metrics">
      <article className="agui-metric"><span>Run status</span><strong>{runStatus}</strong></article>
      <article className="agui-metric"><span>Tool calls</span><strong>{eventCounts.tools}</strong></article>
      <article className="agui-metric"><span>Specialist updates</span><strong>{eventCounts.specialists}</strong></article>
      <article className="agui-metric"><span>Evidence tables</span><strong>{eventCounts.tables}</strong></article>
      <article className="agui-metric"><span>Performance events</span><strong>{eventCounts.performance}</strong></article>
    </section>

    {runId && <section className="agui-card"><div className="agui-label">Root run ID</div><div className="agui-code" style={{marginTop:7}}>{runId}</div>
      {taskResult && <div className="agui-muted">Lifecycle metadata and evidence are rendered from the separate persisted event stream.</div>}
    </section>}

    {specialistCards.length > 0 && <section className="agui-card">
      <h2>Specialists</h2><div className="agui-list">
        {specialistCards.map((item, index) => <article className="agui-item" key={String(item.specialistRunId) + index}>
          <div className="agui-item-head"><strong>{String(item.specialistId ?? "Specialist")}</strong><span>{String(item.status ?? "unknown")}</span></div>
          <div className="agui-muted agui-code">{String(item.specialistRunId ?? "")}</div>
          {typeof item.failureCode === "string" && <div className="agui-error">{item.failureCode}</div>}
        </article>)}
      </div>
    </section>}

    {evidenceCards.length > 0 && <section className="agui-card">
      <h2>Evidence</h2><div className="agui-list">
        {evidenceCards.map((item, index) => <article className="agui-item" key={String(item.evidenceRef ?? item.sourceToolId) + index}>
          <div className="agui-item-head"><strong>{String(item.title ?? item.sourceToolId ?? "Tool evidence")}</strong><span>{item.complete === false ? "Partial result" : "Complete result"}</span></div>
          <div className="agui-muted">{item.displayedCount ?? item.rows?.length ?? 0} displayed · {item.totalCount ?? "unknown"} total</div>
          {item.evidenceRef && <div className="agui-muted agui-code">Evidence: {item.evidenceRef}</div>}
          <div className="agui-scroll"><table className="agui-table">
            <thead><tr>{(item.columns ?? []).map(column => <th key={column.key}>{column.label}</th>)}</tr></thead>
            <tbody>{(item.rows ?? []).map((row, rowIndex) => <tr key={rowIndex}>
              {(item.columns ?? []).map(column => <td key={column.key}>{String(row[column.key] ?? "—")}</td>)}
            </tr>)}</tbody>
          </table></div>
        </article>)}
      </div>
    </section>}

    {approvalCards.length > 0 && <section className="agui-card">
      <h2>Approval activity</h2><div className="agui-list">
        {approvalCards.map((item, index) => <article className="agui-item" key={item.name + index}>
          <div className="agui-item-head"><strong>{item.name.endsWith("required") ? "Approval required" : "Approval execution"}</strong><span>{String(item.value.status ?? "pending")}</span></div>
          <div>{String(item.value.actionSummary ?? item.value.summary ?? "Approval event received.")}</div>
          <div className="agui-muted">Approval ID: {String(item.value.approvalId ?? "not supplied")}</div>
          {item.value.verified === false && <div className="agui-error">External verification has not confirmed the action.</div>}
        </article>)}
      </div>
    </section>}

    {performanceCards.length > 0 && <section className="agui-card">
      <h2>Performance</h2><div className="agui-list">
        {performanceCards.map((item, index) => <article className="agui-item" key={item.name + index}>
          <div className="agui-item-head"><strong>{String(item.value.toolId ?? item.name)}</strong><span>{String(item.value.status ?? "recorded")}</span></div>
          <div className="agui-muted">{typeof item.value.elapsedMs === "number" ? item.value.elapsedMs + " ms" : "Duration unavailable"} · {String(item.value.displayedRows ?? "—")} displayed rows</div>
        </article>)}
      </div>
    </section>}

    <section className="agui-card">
      <div className="agui-head"><h2>Activity timeline</h2><span className="agui-muted">{events.length} event(s) loaded</span></div>
      <div className="agui-list" style={{marginTop:10}}>
        {events.map((item) => <article className="agui-item" key={item.sequence}>
          <div className="agui-item-head"><strong>#{item.sequence} · {String(item.event.type ?? "EVENT")}</strong><span>{showTime(item.event.timestamp)}</span></div>
          <div className="agui-muted">{String(item.event.toolCallName ?? item.event.stepName ?? item.event.name ?? item.event.message ?? "")}</div>
        </article>)}
        {!events.length && <div className="agui-muted">No events loaded yet. Start a task or replay an existing task ID.</div>}
      </div>
    </section>
  </div>;
}
