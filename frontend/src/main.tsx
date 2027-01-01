import React, { useCallback, useEffect, useMemo, useState } from "react";
import ReactDOM from "react-dom/client";
import AutomationWorkspace from "./AutomationWorkspace";
import ScriptBatchWorkspace from "./ScriptBatchWorkspace";
import AguiExecutionWorkspace from "./AguiExecutionWorkspace";

type ModuleKey =
  | "overview" | "users" | "roles" | "permissions" | "tools"
  | "specialists" | "integrations" | "policies" | "models" | "settings" | "audit" | "automation" | "execution" | "script-batches";

type ModuleDefinition = {
  label: string;
  group: string;
  path: string;
  samplePath?: string;
  sampleBody?: string;
  description: string;
};

const modules: Record<ModuleKey, ModuleDefinition> = {
  overview: {
    label: "Overview",
    group: "Platform",
    path: "/api/v1/admin/capabilities",
    description: "Live control-plane capability and tenant status from the authenticated API.",
  },
  users: {
    label: "Users & sessions",
    group: "Identity",
    path: "/api/v1/admin/users",
    samplePath: "/api/v1/admin/users",
    sampleBody: JSON.stringify({
      principal_id: "OIDC_SUBJECT_ID",
      display_name: "Technician name",
      email: "technician@example.com",
      status: "pending",
    }, null, 2),
    description: "Map identity-provider subjects into this tenant, activate or disable them, and assign local roles.",
  },
  roles: {
    label: "Roles & permissions",
    group: "Identity",
    path: "/api/v1/admin/roles",
    samplePath: "/api/v1/admin/roles",
    sampleBody: JSON.stringify({
      role_id: "desktop-support",
      display_name: "Desktop Support",
      description: "Approved workstation support activities.",
    }, null, 2),
    description: "Create tenant roles and replace their permission grants or exact resource scopes.",
  },
  permissions: {
    label: "Permission catalogue",
    group: "Identity",
    path: "/api/v1/admin/permissions",
    description: "Read the supported permission identifiers. Grants are persisted against users and roles.",
  },
  tools: {
    label: "Tool catalogue",
    group: "Governance",
    path: "/api/v1/admin/tools",
    samplePath: "/api/v1/admin/tools",
    sampleBody: JSON.stringify({
      tool_id: "ninjaone.device.read",
      version: "1",
      description: "Read device inventory.",
      integration_id: "ninjaone",
      operation_id: "device.read",
      risk: "read",
      permission: "device:read",
      input_schema: { type: "object", required: ["device_id"], properties: { device_id: { type: "string" } } },
      output_schema: { type: "object", properties: { device_id: { type: "string" } } },
      resource_scope_required: true,
      resource_ref_field: "device_id",
      idempotency: "safe",
      timeout_seconds: 30,
      enabled: false,
    }, null, 2),
    description: "Register typed integration operations. Enable only after policy, scope and verification review.",
  },
  specialists: {
    label: "Specialists",
    group: "Governance",
    path: "/api/v1/admin/specialists",
    samplePath: "/api/v1/admin/specialists/inventory",
    sampleBody: JSON.stringify({
      specialist_id: "inventory",
      display_name: "Inventory",
      responsibility: "Read and correlate device and asset inventory.",
      execution_mode: "deterministic",
      allowed_tool_ids: [],
      can_delegate: false,
      max_delegation_depth: 0,
      max_tool_calls: 30,
      max_model_calls: 0,
      enabled: false,
    }, null, 2),
    description: "Configure bounded specialists, explicit ToolGateway allowlists and call/delegation budgets.",
  },
  integrations: {
    label: "Integrations",
    group: "Governance",
    path: "/api/v1/admin/integrations",
    samplePath: "/api/v1/admin/integrations",
    sampleBody: JSON.stringify({
      integration_id: "ninjaone",
      display_name: "NinjaOne EU",
      vendor: "NinjaOne",
      product: "RMM",
      base_url: "https://eu.ninjarmm.com",
      auth_mode: "application",
      credential_ref: "vault://tenant/integration/credential",
      config_json: { region: "eu" },
      enabled: false,
    }, null, 2),
    description: "Manage connector metadata and secret-manager references. Secret values are never accepted.",
  },
  policies: {
    label: "Policies",
    group: "Governance",
    path: "/api/v1/admin/policies",
    samplePath: "/api/v1/admin/policies",
    sampleBody: JSON.stringify({
      policy_id: "baseline-security",
      display_name: "Baseline Security",
      description: "Baseline deny and approval controls.",
      definition: {
        denied_permissions_by_role: { helpdesk: ["device:write"] },
        approval_required_permissions: ["device:write"],
        approval_required_risks: ["high", "destructive"],
      },
    }, null, 2),
    description: "Create immutable policy definitions and activate one tenant policy version at a time.",
  },
  models: {
    label: "Model providers",
    group: "Platform",
    path: "/api/v1/admin/model-providers",
    samplePath: "/api/v1/admin/model-providers/local-ollama",
    sampleBody: JSON.stringify({
      provider_id: "local-ollama",
      display_name: "Local Ollama",
      provider_type: "ollama",
      base_url: "http://localhost:11434",
      model_name: "qwen-local",
      settings_json: {},
      enabled: false,
    }, null, 2),
    description: "Store provider metadata and credential references without persisting tokens or keys.",
  },
  settings: {
    label: "Platform settings",
    group: "Platform",
    path: "/api/v1/admin/settings",
    samplePath: "/api/v1/admin/settings/workflow.max_tool_calls",
    sampleBody: JSON.stringify({ value: 40 }, null, 2),
    description: "Edit only explicitly allowlisted operational settings with validated value types.",
  },
  audit: {
    label: "Audit & evidence",
    group: "Operations",
    path: "/api/v1/admin/audit/events",
    samplePath: "/api/v1/admin/audit/verify",
    description: "Inspect tenant audit records and verify the stored hash chain.",
  },
  automation: {
    label: "Automation workspace",
    group: "Operations",
    path: "/api/v1/automation/whoami",
    description: "Technician workspace for delegated NinjaOne access, device-specific library scripts, approvals and guarded submission.",
  },
  execution: {
    label: "Execution Studio",
    group: "Operations",
    path: "/api/v1/agui/tasks",
    description: "Run bounded specialist plans and inspect replayable AG-UI lifecycle events, evidence tables and execution performance.",
  },
  "script-batches": {
    label: "Script batch runner",
    group: "Operations",
    path: "/api/v1/automation/ninjaone/script-batches",
    description: "Prepare per-device approvals, submit Automation Library scripts and reconcile execution outcomes.",
  },
};

const apiBase = (import.meta as ImportMeta & { env?: { VITE_API_BASE_URL?: string } }).env?.VITE_API_BASE_URL ?? "";

function App() {
  const [active, setActive] = useState<ModuleKey>("overview");
  const [tokenDraft, setTokenDraft] = useState("");
  const [accessToken, setAccessToken] = useState("");
  const [identity, setIdentity] = useState<{
    principal_id: string;
    tenant_id: string;
    principal_type: string;
    roles: string[];
  } | null>(null);
  const [connectionError, setConnectionError] = useState("");
  const [loading, setLoading] = useState(false);
  const [requestPath, setRequestPath] = useState(modules.overview.path);
  const [method, setMethod] = useState<"GET" | "POST" | "PUT" | "PATCH">("GET");
  const [body, setBody] = useState("");
  const [result, setResult] = useState<unknown>(null);
  const [requestError, setRequestError] = useState("");
  const [lastStatus, setLastStatus] = useState<number | null>(null);

  const isPlatformOwner = identity?.principal_type === "administrator" || identity?.roles.includes("platform-owner") === true;
  const visibleModuleKeys = useMemo(
    () => (Object.keys(modules) as ModuleKey[]).filter((key) => isPlatformOwner || key === "automation" || key === "execution" || key === "script-batches"),
    [isPlatformOwner],
  );
  const groups = useMemo(
    () => [...new Set(visibleModuleKeys.map((key) => modules[key].group))],
    [visibleModuleKeys],
  );

  const execute = useCallback(async (
    path: string,
    verb: "GET" | "POST" | "PUT" | "PATCH",
    jsonBody?: string,
    bearer: string = accessToken,
  ) => {
    if (!bearer) {
      setRequestError("Connect with a verified Platform Owner access token first.");
      return null;
    }
    if (!path.startsWith("/api/v1/admin/") || path.startsWith("//") || path.includes("://")) {
      setRequestError("Requests must stay within /api/v1/admin/.");
      return null;
    }
    setLoading(true);
    setRequestError("");
    setLastStatus(null);
    try {
      const headers: Record<string, string> = { Authorization: `Bearer ${bearer}` };
      const options: RequestInit = { method: verb, headers, cache: "no-store" };
      if (verb !== "GET") {
        if (!jsonBody?.trim()) throw new Error("A JSON request body is required for this method.");
        JSON.parse(jsonBody);
        headers["Content-Type"] = "application/json";
        options.body = jsonBody;
      }
      const response = await fetch(`${apiBase}${path}`, options);
      setLastStatus(response.status);
      const text = await response.text();
      let parsed: unknown;
      try { parsed = text ? JSON.parse(text) : { status: response.status }; }
      catch { parsed = { response: text }; }
      setResult(parsed);
      if (!response.ok) {
        const detail = typeof parsed === "object" && parsed !== null && "detail" in parsed
          ? String((parsed as { detail: unknown }).detail)
          : `Request failed with HTTP ${response.status}`;
        setRequestError(detail);
      }
      return response.ok ? parsed : null;
    } catch (error) {
      setRequestError(error instanceof Error ? error.message : "Request failed.");
      setResult(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, [accessToken]);

  const connect = async () => {
    setConnectionError("");
    setLoading(true);
    try {
      const response = await fetch(`${apiBase}/api/v1/automation/whoami`, {
        headers: { Authorization: `Bearer ${tokenDraft.trim()}` },
        cache: "no-store",
      });
      const verified = await response.json();
      if (!response.ok || !verified || typeof verified !== "object" ||
          !("principal_id" in verified) || !("tenant_id" in verified)) {
        throw new Error("Authentication failed. Use a valid OIDC access token for this tenant.");
      }
      const roles = Array.isArray(verified.roles) ? verified.roles.map(String) : [];
      const nextIdentity = {
        principal_id: String(verified.principal_id),
        tenant_id: String(verified.tenant_id),
        principal_type: String(verified.principal_type ?? "technician"),
        roles,
      };
      setAccessToken(tokenDraft.trim());
      setIdentity(nextIdentity);
      setTokenDraft("");
      const owner = nextIdentity.principal_type === "administrator" || roles.includes("platform-owner");
      setActive(owner ? "overview" : "automation");
      if (owner) {
        setRequestPath(modules.overview.path);
        await execute(modules.overview.path, "GET", undefined, tokenDraft.trim());
      } else {
        setRequestPath(modules.automation.path);
      }
    } catch (error) {
      setConnectionError(error instanceof Error ? error.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const selected = modules[active];
    setRequestPath(selected.path);
    setMethod("GET");
    setBody(selected.sampleBody ?? "");
    setRequestError("");
    setResult(null);
    setLastStatus(null);
    if (accessToken && active !== "automation" && active !== "execution" && active !== "script-batches") {
      void execute(selected.path, "GET");
    }
  }, [active, accessToken, execute]);

  const disconnect = () => {
    setAccessToken("");
    setIdentity(null);
    setResult(null);
    setTokenDraft("");
    setRequestError("");
    setConnectionError("");
  };

  const selected = modules[active];

  return <div className="shell">
    <style>{`
      :root{font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#e5e7eb;background:#0b1120}
      *{box-sizing:border-box}body{margin:0;min-width:320px;background:#0b1120}
      .shell{min-height:100vh;display:grid;grid-template-columns:250px minmax(0,1fr)}
      .side{background:#0f172a;border-right:1px solid #263247;padding:22px 14px;display:flex;flex-direction:column;gap:12px}
      .brand{display:flex;align-items:center;gap:11px;padding:5px 8px 22px}.logo{width:40px;height:40px;border-radius:11px;background:#1d4ed8;display:grid;place-items:center;font-weight:800}
      .brand b,.brand small{display:block}.brand small{font-size:11px;color:#94a3b8;margin-top:3px}.nav-caption,.group{font-size:10px;letter-spacing:.13em;font-weight:700;color:#8293aa;padding:8px 9px}.group{text-transform:uppercase;letter-spacing:.1em}
      .nav{width:100%;border:0;background:transparent;color:#afbdd0;text-align:left;padding:9px 10px;border-radius:7px;font-size:13px;cursor:pointer}.nav:hover{background:#18253a}.nav.active{background:#1d3151;color:white}
      .side-foot{margin-top:auto;border-top:1px solid #263247;padding:15px 8px 2px;color:#94a3b8;font-size:10px}
      main{width:100%;max-width:1480px;margin:0 auto;padding:30px clamp(18px,4vw,56px)}.top{display:flex;justify-content:space-between;align-items:center;gap:20px;border-bottom:1px solid #263247;padding-bottom:20px;margin-bottom:22px}
      h1{font-size:25px;margin:6px 0 0}.eyebrow{font-size:10px;letter-spacing:.13em;font-weight:700;color:#8293aa}.env{border:1px solid #365276;color:#93c5fd;border-radius:5px;padding:6px 9px;font-size:10px;font-weight:700}
      .connect,.panel,.metric{border:1px solid #26364e;background:#111c30;border-radius:11px}.connect{padding:15px 17px;margin-bottom:18px}.connect-row{display:flex;gap:9px;align-items:center}.connect input{flex:1;min-width:120px;background:#0b1425;border:1px solid #34445d;color:#e5e7eb;border-radius:7px;padding:10px 12px;font-size:12px}
      button.action{background:#2563eb;border:0;border-radius:7px;color:white;padding:10px 14px;font-size:12px;font-weight:650;cursor:pointer}button.action:disabled{opacity:.5;cursor:not-allowed}.secondary{background:#243248!important}.identity{font-size:11px;color:#9eacc1;margin-top:9px}
      .welcome{padding:25px;border:1px solid #26364e;border-radius:11px;background:#111c30}.welcome h2{font-size:23px;margin:8px 0}.welcome p,.panel p{color:#9eacc1;font-size:13px;line-height:1.6;max-width:760px}
      .grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-top:15px}.metric{padding:17px}.metric strong{font-size:18px;display:block;margin:8px 0}.metric span{font-size:11px;color:#94a3b8}
      .panel{padding:20px;margin-top:16px}.panel h2{font-size:17px;margin:0 0 7px}.panel p{margin:0 0 16px}.toolbar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
      .request-grid{display:grid;grid-template-columns:minmax(190px,1fr) 110px;gap:9px;margin-top:16px}.field{background:#0b1425;border:1px solid #34445d;color:#e5e7eb;border-radius:7px;padding:10px 11px;font-size:12px;width:100%}
      textarea.field{min-height:215px;resize:vertical;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px;line-height:1.55}
      pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#091321;border:1px solid #26364e;padding:14px;border-radius:8px;color:#cbd5e1;font-size:11px;line-height:1.55;max-height:480px;overflow:auto}
      .status{font-size:11px;color:#93c5fd}.error{color:#fca5a5;font-size:12px;margin-top:10px}.success{color:#6ee7b7;font-size:11px}
      .token-note{color:#8090a7;font-size:10px;margin-top:8px}.muted{color:#8494aa;font-size:11px}
      footer{color:#64748b;font-size:10px;margin-top:24px}
      @media(max-width:900px){.shell{grid-template-columns:205px 1fr}.grid{grid-template-columns:1fr 1fr}}
      @media(max-width:650px){.shell{grid-template-columns:1fr}.side{display:none}main{padding:18px 13px}.top{align-items:flex-start}.connect-row{flex-wrap:wrap}.connect input{flex-basis:100%}.request-grid{grid-template-columns:1fr}.grid{grid-template-columns:1fr 1fr}}
    `}</style>
    <aside className="side">
      <div className="brand"><div className="logo">EH</div><div><b>Enterprise IT</b><small>Platform Owner console</small></div></div>
      <div className="nav-caption">ADMINISTRATION</div>
      {groups.map(group => <div key={group}>
        <div className="group">{group}</div>
        {visibleModuleKeys.filter(key => modules[key].group === group).map(key =>
          <button key={key} className={active === key ? "nav active" : "nav"} onClick={() => setActive(key)}>
            {modules[key].label}
          </button>
        )}
      </div>)}
      <div className="side-foot">Tenant-scoped control plane<br/>Mutations are audited</div>
    </aside>
    <main>
      <header className="top">
        <div><div className="eyebrow">PLATFORM OWNER CONSOLE</div><h1>{selected.label}</h1></div>
        <span className="env">CONTROL PLANE</span>
      </header>

      <section className="connect">
        <div className="toolbar"><div><div className="eyebrow">IDENTITY</div><strong style={{fontSize:13}}>OIDC access token</strong></div>
          {identity && <button className="action secondary" onClick={disconnect}>Disconnect</button>}
        </div>
        {!identity ? <>
          <div className="connect-row" style={{marginTop:10}}>
            <input type="password" autoComplete="off" placeholder="Paste a short-lived OIDC access token" value={tokenDraft} onChange={event => setTokenDraft(event.target.value)} />
            <button className="action" onClick={() => void connect()} disabled={loading || !tokenDraft.trim()}>{loading ? "Verifying…" : "Connect"}</button>
          </div>
          <div className="token-note">Held in page memory only. It is not saved to localStorage, sessionStorage or application logs. Use an access token, never a refresh token.</div>
          {connectionError && <div className="error">{connectionError}</div>}
        </> : <div className="identity"><span className="success">● Connected</span> · {identity.principal_id} · Tenant {identity.tenant_id}</div>}
      </section>

      {active === "automation" ? (
        <AutomationWorkspace
          apiBase={apiBase}
          accessToken={accessToken}
          principalRoles={identity?.roles ?? []}
          principalType={identity?.principal_type ?? ""}
        />
      ) : active === "execution" ? (
        <AguiExecutionWorkspace
          apiBase={apiBase}
          accessToken={accessToken}
          principalRoles={identity?.roles ?? []}
          principalType={identity?.principal_type ?? ""}
        />
      ) : active === "script-batches" ? (
        <ScriptBatchWorkspace apiBase={apiBase} accessToken={accessToken} />
      ) : active === "overview" ? <>
        <section className="welcome">
          <div className="eyebrow">TENANT CONTROL PLANE</div>
          <h2>Manage the rules and resources that govern IT automation.</h2>
          <p>Identity mappings, role permissions, resource scopes, typed tools, bounded specialists, integration metadata, policy versions, model provider metadata and audit evidence are persisted by the administration API.</p>
        </section>
        <section className="grid">
          <article className="metric"><span>Security boundary</span><strong>OIDC + tenant scope</strong><span>Identity claims are verified server-side.</span></article>
          <article className="metric"><span>Administration writes</span><strong>Audited transactions</strong><span>Mutation and audit event share a database transaction.</span></article>
          <article className="metric"><span>Secret handling</span><strong>References only</strong><span>Credential values are not accepted by admin forms.</span></article>
        </section>
        <section className="panel"><h2>Important operating notes</h2><p>New user mappings start pending by default. Activate a mapping only after the subject is confirmed in your identity provider. Platform Owner is assigned through a verified IdP claim and cannot be granted through local role assignment. New tools, specialists and integrations remain disabled until reviewed.</p></section>
      </> : <>
        <section className="panel">
          <h2>{selected.label}</h2>
          <p>{selected.description}</p>
          <div className="toolbar">
            <span className="muted">API explorer · Same-origin requests only</span>
            <button className="action secondary" onClick={() => void execute(selected.path, "GET")} disabled={!accessToken || loading}>Reload</button>
          </div>
          <div className="request-grid">
            <input className="field" aria-label="API path" value={requestPath} onChange={event => setRequestPath(event.target.value)} />
            <select className="field" value={method} onChange={event => setMethod(event.target.value as "GET" | "POST" | "PUT" | "PATCH")}>
              <option>GET</option><option>POST</option><option>PUT</option><option>PATCH</option>
            </select>
          </div>
          {method !== "GET" && <textarea className="field" style={{marginTop:9}} spellCheck={false} value={body} onChange={event => setBody(event.target.value)} />}
          <div className="toolbar" style={{marginTop:10}}>
            <span className="muted">Review every write and its target before submitting.</span>
            <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
              {selected.sampleBody && <button className="action secondary" onClick={() => {
                setRequestPath(selected.samplePath ?? selected.path);
                setMethod(selected.samplePath && selected.samplePath !== selected.path ? "PUT" : "POST");
                setBody(selected.sampleBody ?? "");
              }}>Load write example</button>}
              <button className="action" onClick={() => void execute(requestPath, method, body)} disabled={!accessToken || loading}>
                {loading ? "Sending…" : "Send request"}
              </button>
            </div>
          </div>
          {requestError && <div className="error">{requestError}</div>}
          {lastStatus !== null && <div className="status" style={{marginTop:12}}>HTTP {lastStatus}</div>}
          {result !== null && <pre>{JSON.stringify(result, null, 2)}</pre>}
        </section>
      </>}
      <footer>Enterprise IT Harness · Tenant-scoped administration and guarded automation · Browser OIDC login remains externally supplied</footer>
    </main>
  </div>;
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>,
);
