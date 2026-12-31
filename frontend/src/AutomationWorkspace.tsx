import React, { useCallback, useEffect, useMemo, useState } from "react";

type Props = { apiBase: string; accessToken: string; principalRoles: string[]; principalType: string };
type Device = Record<string, unknown> & { id: number | string };
type Script = {
  id: number;
  uid?: string;
  name: string;
  language?: string;
  description?: string;
  architecture?: string[];
};
type RunAsOption = { value: string; label: string };
type Approval = {
  approval_id: string;
  requester_id: string;
  action_summary: string;
  status: string;
  expires_at_epoch: number;
  required_approver_roles: string[];
  approver_id?: string | null;
};
type PendingSubmission = {
  approval_id: string;
  action_id: string;
  idempotency_key: string;
  device_id: number;
  script_id: number;
  run_as: string;
  action_summary: string;
  status: string;
  expires_at_epoch: number;
  required_approver_roles: string[];
};
type Connection = { connected: boolean; expires_at_epoch?: number | null; scopes?: string[] };

const approverRoles = new Set(["it-admin", "security-admin", "platform-owner"]);

function displayDevice(device: Device): string {
  const title = String(device.systemName ?? device.name ?? device.dnsName ?? `Device ${device.id}`);
  const dns = typeof device.dnsName === "string" && device.dnsName !== title ? ` · ${device.dnsName}` : "";
  return `${title}${dns} · ID ${device.id}`;
}

export default function AutomationWorkspace({ apiBase, accessToken, principalRoles, principalType }: Props) {
  const [connection, setConnection] = useState<Connection | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [scripts, setScripts] = useState<Script[]>([]);
  const [runAsOptions, setRunAsOptions] = useState<RunAsOption[]>([]);
  const [scriptId, setScriptId] = useState("");
  const [runAs, setRunAs] = useState("");
  const [pending, setPending] = useState<PendingSubmission | null>(null);
  const [requestStatus, setRequestStatus] = useState<Approval | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [lastSubmission, setLastSubmission] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const headers = useMemo(() => ({
    Authorization: `Bearer ${accessToken}`,
    "Content-Type": "application/json",
  }), [accessToken]);

  const api = useCallback(async <T,>(path: string, method = "GET", body?: unknown): Promise<T> => {
    if (!path.startsWith("/api/v1/") || path.startsWith("//") || path.includes("://")) {
      throw new Error("Automation requests must stay within the versioned API.");
    }
    const response = await fetch(`${apiBase}${path}`, {
      method,
      headers,
      cache: "no-store",
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    const raw = await response.text();
    let parsed: unknown = {};
    try { parsed = raw ? JSON.parse(raw) : {}; }
    catch { parsed = { detail: raw }; }
    if (!response.ok) {
      const detail = typeof parsed === "object" && parsed !== null && "detail" in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `Request failed with HTTP ${response.status}`;
      throw new Error(detail);
    }
    return parsed as T;
  }, [apiBase, headers]);

  const loadConnection = useCallback(async () => {
    const result = await api<Connection>("/api/v1/automation/ninjaone/connection");
    setConnection(result);
    return result;
  }, [api]);

  const loadDevices = useCallback(async () => {
    const result = await api<{ items: Device[] }>("/api/v1/automation/ninjaone/devices");
    const rows = Array.isArray(result.items) ? result.items : [];
    setDevices(rows);
    if (rows.length && !rows.some((item) => String(item.id) === deviceId)) {
      setDeviceId(String(rows[0].id));
    }
  }, [api, deviceId]);

  const loadApprovals = useCallback(async () => {
    const result = await api<{ items: Approval[] }>("/api/v1/automation/approvals/pending");
    setApprovals(Array.isArray(result.items) ? result.items : []);
  }, [api]);

  const canApprove = principalRoles.some((role) => approverRoles.has(role));
  const isTechnician = principalType === "technician";
  const refreshAll = useCallback(async () => {
    setError("");
    setBusy("refresh");
    try {
      if (isTechnician) {
        await loadConnection();
        await loadDevices();
      } else {
        setConnection(null);
        setDevices([]);
      }
      if (canApprove) {
        try { await loadApprovals(); } catch { setApprovals([]); }
      } else {
        setApprovals([]);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load automation workspace.");
    } finally {
      setBusy("");
    }
  }, [canApprove, isTechnician, loadApprovals, loadConnection, loadDevices]);

  useEffect(() => { void refreshAll(); }, [refreshAll]);

  const connectNinjaOne = async () => {
    setError("");
    setBusy("connect");
    if (!isTechnician) return;
    const popup = window.open("about:blank", "_blank");
    if (!popup) {
      setBusy("");
      setError("The browser blocked the sign-in window. Allow pop-ups and retry.");
      return;
    }
    try {
      const result = await api<{ authorization_url: string }>(
        "/api/v1/integrations/ninjaone/oauth/authorize?integration_id=ninjaone",
        "POST",
        {},
      );
      popup.opener = null;
      popup.location.href = result.authorization_url;
      setNotice("NinjaOne sign-in opened in a new tab. Complete sign-in there, then refresh the connection status.");
    } catch (cause) {
      popup.close();
      setError(cause instanceof Error ? cause.message : "Could not start NinjaOne sign-in.");
    } finally {
      setBusy("");
    }
  };

  const loadOptions = async (selectedDeviceId = deviceId) => {
    if (!selectedDeviceId) return;
    setError("");
    setBusy("options");
    setScripts([]);
    setRunAsOptions([]);
    setScriptId("");
    setRunAs("");
    try {
      const result = await api<{
        scripts: Script[];
        run_as_options: RunAsOption[];
      }>(`/api/v1/automation/ninjaone/devices/${encodeURIComponent(selectedDeviceId)}/scripting-options`);
      setScripts(Array.isArray(result.scripts) ? result.scripts : []);
      setRunAsOptions(Array.isArray(result.run_as_options) ? result.run_as_options : []);
      if (result.scripts?.length) setScriptId(String(result.scripts[0].id));
      if (result.run_as_options?.length) setRunAs(result.run_as_options[0].value);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not retrieve device script options.");
    } finally {
      setBusy("");
    }
  };

  const createRequest = async () => {
    if (!isTechnician || !deviceId || !scriptId || !runAs) return;
    setError("");
    setNotice("");
    setBusy("request");
    try {
      const result = await api<PendingSubmission>(
        "/api/v1/automation/ninjaone/requests",
        "POST",
        { device_id: Number(deviceId), script_id: Number(scriptId), run_as: runAs },
      );
      const submission: PendingSubmission = {
        ...result,
        device_id: Number(deviceId),
        script_id: Number(scriptId),
        run_as: runAs,
      };
      setPending(submission);
      setRequestStatus({
        approval_id: result.approval_id,
        requester_id: "",
        action_summary: result.action_summary,
        status: result.status,
        expires_at_epoch: result.expires_at_epoch,
        required_approver_roles: result.required_approver_roles,
      });
      setNotice("Approval request created. The script has not been submitted to NinjaOne.");
      try { await loadApprovals(); } catch { /* technicians may not be approvers */ }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not create the approval request.");
    } finally {
      setBusy("");
    }
  };

  const refreshRequest = async () => {
    if (!pending) return;
    setError("");
    setBusy("status");
    try {
      const result = await api<Approval>(`/api/v1/automation/requests/${pending.approval_id}`);
      setRequestStatus(result);
      setNotice(`Approval status: ${result.status}.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not refresh approval status.");
    } finally {
      setBusy("");
    }
  };

  const executeApproved = async () => {
    if (!isTechnician || !pending || requestStatus?.status !== "approved") return;
    setError("");
    setNotice("");
    setBusy("execute");
    try {
      const result = await api<Record<string, unknown>>(
        "/api/v1/automation/ninjaone/execute",
        "POST",
        {
          device_id: pending.device_id,
          script_id: pending.script_id,
          run_as: pending.run_as,
          approval_id: pending.approval_id,
          action_id: pending.action_id,
          idempotency_key: pending.idempotency_key,
        },
      );
      setLastSubmission(result);
      setNotice("NinjaOne accepted the script submission. This acknowledgement does not confirm completion or output.");
      await refreshRequest();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Submission could not be confirmed. Do not retry automatically.");
    } finally {
      setBusy("");
    }
  };

  const decide = async (approvalId: string, decision: "approved" | "rejected") => {
    setError("");
    setBusy(`decision:${approvalId}`);
    try {
      await api<Approval>(
        `/api/v1/automation/approvals/${approvalId}/decision`,
        "POST",
        { decision },
      );
      await loadApprovals();
      if (pending?.approval_id === approvalId) await refreshRequest();
      setNotice(`Approval ${decision}.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not record the approval decision.");
    } finally {
      setBusy("");
    }
  };

  const showApprovals = canApprove;

  return <div className="aw-root">
    <style>{`
      .aw-root{display:grid;gap:16px}
      .aw-card{background:#111c30;border:1px solid #26364e;border-radius:11px;padding:18px}
      .aw-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
      .aw-card h2{font-size:16px;margin:0 0 6px}.aw-card p{font-size:12px;color:#9eacc1;line-height:1.55;margin:0 0 14px}
      .aw-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
      .aw-field{display:grid;gap:6px}.aw-field label{color:#8ea0b8;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.08em}
      .aw-field select{width:100%;background:#0b1425;border:1px solid #34445d;color:#e5e7eb;border-radius:7px;padding:10px;font-size:12px;min-width:0}
      .aw-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:12px}
      .aw-btn{border:0;border-radius:7px;padding:9px 12px;background:#2563eb;color:white;font-size:11px;font-weight:650;cursor:pointer}
      .aw-btn.secondary{background:#243248}.aw-btn.danger{background:#7f1d1d}.aw-btn:disabled{opacity:.45;cursor:not-allowed}
      .aw-status{border:1px solid #365276;background:#0b1729;color:#bfdbfe;border-radius:7px;padding:11px 12px;font-size:11px;line-height:1.5}
      .aw-success{border-color:#285d4a;color:#a7f3d0}.aw-error{border:1px solid #7f1d1d;background:#2a111b;color:#fecaca;padding:11px;border-radius:7px;font-size:12px}
      .aw-muted{font-size:10px;color:#7f90a8}.aw-list{display:grid;gap:9px}.aw-item{border:1px solid #26364e;background:#0c1728;border-radius:8px;padding:12px}
      .aw-item strong{font-size:12px;display:block}.aw-item small{font-size:10px;color:#8ea0b8;display:block;margin-top:5px;line-height:1.5}
      .aw-tag{font-size:9px;color:#93c5fd;border:1px solid #365276;border-radius:999px;padding:4px 7px}
      .aw-summary{background:#091321;border:1px solid #26364e;border-radius:8px;padding:12px;font-size:11px;line-height:1.6;color:#cbd5e1;overflow-wrap:anywhere}
      @media(max-width:650px){.aw-grid{grid-template-columns:1fr}}
    `}</style>

    {isTechnician && <>
    <section className="aw-card">
      <div className="aw-head">
        <div><h2>NinjaOne technician connection</h2><p>Script submission requires your own delegated NinjaOne sign-in for this browser session.</p></div>
        <span className="aw-tag">{connection?.connected ? "CONNECTED" : "NOT CONNECTED"}</span>
      </div>
      <div className="aw-actions">
        <button className="aw-btn" onClick={() => void connectNinjaOne()} disabled={busy !== "" || !!connection?.connected}>
          {busy === "connect" ? "Opening sign-in…" : "Connect NinjaOne"}
        </button>
        <button className="aw-btn secondary" onClick={() => void refreshAll()} disabled={busy !== ""}>
          {busy === "refresh" ? "Refreshing…" : "Refresh"}
        </button>
        {connection?.expires_at_epoch && <span className="aw-muted">Token expiry: {new Date(connection.expires_at_epoch * 1000).toLocaleString()}</span>}
      </div>
      {connection?.connected && <div className="aw-status aw-success" style={{marginTop:10}}>Delegated connection active for this technician session. Script runs will not use M2M credentials.</div>}
    </section>

    <section className="aw-card">
      <div className="aw-head"><div><h2>Run an approved library script</h2><p>Select a device, then choose only a script and run-as option returned by that device’s NinjaOne scripting-options API.</p></div><span className="aw-tag">SCRIPT TYPE ONLY</span></div>
      <div className="aw-grid">
        <div className="aw-field">
          <label htmlFor="aw-device">Device</label>
          <select id="aw-device" value={deviceId} onChange={(event) => { setDeviceId(event.target.value); setScripts([]); setRunAsOptions([]); }} disabled={busy !== ""}>
            <option value="">Select a device</option>
            {devices.map((device) => <option key={String(device.id)} value={String(device.id)}>{displayDevice(device)}</option>)}
          </select>
        </div>
        <div className="aw-field" style={{alignSelf:"end"}}>
          <button className="aw-btn secondary" onClick={() => void loadOptions()} disabled={!deviceId || busy !== ""}>Load scripts and run-as options</button>
        </div>
        <div className="aw-field">
          <label htmlFor="aw-script">Automation Library script</label>
          <select id="aw-script" value={scriptId} onChange={(event) => setScriptId(event.target.value)} disabled={!scripts.length || busy !== ""}>
            <option value="">Select a library script</option>
            {scripts.map((script) => <option key={script.id} value={String(script.id)}>{script.name} · ID {script.id}{script.language ? ` · ${script.language}` : ""}</option>)}
          </select>
        </div>
        <div className="aw-field">
          <label htmlFor="aw-runas">Run as</label>
          <select id="aw-runas" value={runAs} onChange={(event) => setRunAs(event.target.value)} disabled={!runAsOptions.length || busy !== ""}>
            <option value="">Select a NinjaOne run-as option</option>
            {runAsOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </div>
      </div>
      {deviceId && scripts.length === 0 && <div className="aw-muted" style={{marginTop:10}}>No SCRIPT entries are currently available for this device. ACTION entries are intentionally excluded.</div>}
      {scriptId && scripts.find((item) => String(item.id) === scriptId)?.description && (
        <div className="aw-summary" style={{marginTop:10}}>{scripts.find((item) => String(item.id) === scriptId)?.description}</div>
      )}
      <div className="aw-actions">
        <button className="aw-btn" onClick={() => void createRequest()} disabled={!connection?.connected || !deviceId || !scriptId || !runAs || busy !== ""}>
          {busy === "request" ? "Creating request…" : "Request approval"}
        </button>
        <span className="aw-muted">One device · one SCRIPT library entry · no custom code or parameters.</span>
      </div>
    </section>

    </>}
    {pending && <section className="aw-card">
      <div className="aw-head"><h2>Your script request</h2><span className="aw-tag">{requestStatus?.status?.toUpperCase() ?? pending.status.toUpperCase()}</span></div>
      <div className="aw-summary">{pending.action_summary}</div>
      <div className="aw-actions">
        <button className="aw-btn secondary" onClick={() => void refreshRequest()} disabled={busy !== ""}>Refresh approval status</button>
        <button className="aw-btn" onClick={() => void executeApproved()} disabled={requestStatus?.status !== "approved" || !connection?.connected || busy !== ""}>
          {busy === "execute" ? "Submitting…" : "Submit approved script"}
        </button>
      </div>
      {requestStatus?.status === "pending" && <div className="aw-muted" style={{marginTop:10}}>Waiting for an independent approver. No NinjaOne script request has been sent.</div>}
      {requestStatus?.status === "rejected" && <div className="aw-muted" style={{marginTop:10}}>The request was rejected; it cannot be executed.</div>}
      {lastSubmission && <pre className="aw-summary" style={{marginTop:12,whiteSpace:"pre-wrap"}}>{JSON.stringify(lastSubmission, null, 2)}</pre>}
    </section>}

    {showApprovals && <section className="aw-card">
      <div className="aw-head"><div><h2>Approval queue</h2><p>Only principals with an approved automation approver role can decide these requests. Requesters cannot approve their own actions.</p></div>
        <button className="aw-btn secondary" onClick={() => void loadApprovals()} disabled={busy !== ""}>Refresh queue</button>
      </div>
      <div className="aw-list">
        {approvals.map((approval) => <article className="aw-item" key={approval.approval_id}>
          <strong>{approval.action_summary}</strong>
          <small>Requested by {approval.requester_id} · Expires {new Date(approval.expires_at_epoch * 1000).toLocaleString()}</small>
          <div className="aw-actions">
            <button className="aw-btn" onClick={() => void decide(approval.approval_id, "approved")} disabled={busy !== ""}>Approve</button>
            <button className="aw-btn danger" onClick={() => void decide(approval.approval_id, "rejected")} disabled={busy !== ""}>Reject</button>
          </div>
        </article>)}
      </div>
    </section>}

    {error && <div className="aw-error">{error}</div>}
    {notice && <div className="aw-status">{notice}</div>}
  </div>;
}
