import { useState, type ReactNode } from "react";
import { api } from "../api";
import { useProject } from "../store";
import type { Connection, Discovery, SourceState, SourceType } from "../types";
import Modal from "./Modal";
import SchemaFileForm from "./SchemaFileForm";

const LABELS: Record<SourceType, string> = {
  postgresql: "PostgreSQL", mysql: "MySQL", mariadb: "MariaDB", mssql: "SQL Server", oracle: "Oracle",
  sqlite: "SQLite", duckdb: "DuckDB", snowflake: "Snowflake", clickhouse: "ClickHouse", mongodb: "MongoDB",
  salesforce: "Salesforce", hubspot: "HubSpot", file: "Schema file",
};
const GROUPS: { label: string; types: SourceType[] }[] = [
  { label: "Databases", types: ["postgresql", "mysql", "mariadb", "mssql", "oracle", "mongodb", "sqlite", "duckdb"] },
  { label: "Warehouses", types: ["snowflake", "clickhouse"] },
  { label: "CRM and apps", types: ["salesforce", "hubspot"] },
  { label: "Files", types: ["file"] },
];
const FILE_TYPES: SourceType[] = ["sqlite", "duckdb"];
const SAAS: SourceType[] = ["salesforce", "hubspot"];
const PORTS: Partial<Record<SourceType, number>> = { postgresql: 5432, mysql: 3306, mariadb: 3306, mssql: 1433,
  oracle: 1521, clickhouse: 8123, mongodb: 27017 };
const SF_METHODS: [string, string][] = [
  ["client_credentials", "Connected app, client credentials (recommended)"],
  ["jwt", "Connected app, JWT bearer with a certificate"],
  ["refresh_token", "Refresh token"],
  ["token", "Access token"],
  ["password", "Username and password"],
];
const SNOW_METHODS: [string, string][] = [
  ["password", "Password"], ["keypair", "Key pair"], ["externalbrowser", "SSO in a browser"], ["oauth", "OAuth token"],
];

export const typeLabel = (t: string | null | undefined) => (t ? LABELS[t as SourceType] ?? t : "");
export const isSaas = (t: string | null | undefined) => SAAS.includes(t as SourceType);

type SecretKey = "password" | "token" | "client_secret";
type SecretState = Record<SecretKey, { mode: "inline" | "env"; value: string; env: string }>;

function SecretField({ label, hint, envPlaceholder, state, onChange, keepHint }: {
  label: string; hint?: ReactNode; envPlaceholder: string; keepHint?: boolean;
  state: SecretState[SecretKey]; onChange: (s: SecretState[SecretKey]) => void;
}) {
  return (
    <div className="field">
      <span>{label}</span>
      <div className="row">
        <label className="check"><input type="radio" checked={state.mode === "inline"} onChange={() => onChange({ ...state, mode: "inline" })} /> Enter it now</label>
        <label className="check"><input type="radio" checked={state.mode === "env"} onChange={() => onChange({ ...state, mode: "env" })} /> Environment variable on the server</label>
      </div>
      {state.mode === "inline"
        ? <input className="input" type="password" autoComplete="new-password" aria-label={label} value={state.value}
            placeholder={keepHint ? "Leave blank to keep the current value" : ""} onChange={(e) => onChange({ ...state, value: e.target.value })} />
        : <input className="input mono" aria-label={`${label} environment variable`} value={state.env} placeholder={envPlaceholder}
            onChange={(e) => onChange({ ...state, env: e.target.value })} />}
      <span className="hint">{state.mode === "inline"
        ? "Kept in the server's memory only; you'll be asked again after a restart." : "Nothing secret is stored; the server reads the variable when it connects."}
        {hint ? <> {hint}</> : null}</span>
    </div>
  );
}

const parseOptions = (text: string) => {
  const opts: Record<string, string> = {};
  for (const line of text.split(/\n|;/)) {
    const [k, ...v] = line.split("=");
    if (k.trim() && v.length) opts[k.trim()] = v.join("=").trim();
  }
  return opts;
};

export default function SourceForm({ existing, onClose }: { existing?: SourceState; onClose: () => void }) {
  const { project, meta, replace, toast } = useProject();
  const c0 = existing?.spec.connection;
  const o0 = { ...(c0?.options ?? {}) };
  const warehouse0 = o0.warehouse ?? "", role0 = o0.role ?? "";
  if (c0?.source_type === "snowflake") { delete o0.warehouse; delete o0.role; }
  const [name, setName] = useState(existing?.spec.name ?? "");
  const [type, setType] = useState<SourceType>(c0?.source_type ?? "duckdb");
  const [mode, setMode] = useState<"fields" | "url">(c0?.url && !isSaas(c0.source_type) ? "url" : "fields");
  const [f, setF] = useState({
    host: c0?.host ?? "", port: c0?.port ? String(c0.port) : "", database: c0?.database ?? "",
    username: c0?.username ?? "", account: c0?.account ?? "", url: c0?.url ?? "",
    auth_method: c0?.auth_method ?? "", client_id: c0?.client_id ?? "", private_key_path: c0?.private_key_path ?? "",
    warehouse: warehouse0, role: role0,
    options: Object.entries(o0).map(([k, v]) => `${k}=${v}`).join("\n"),
  });
  const [secrets, setSecrets] = useState<SecretState>({
    password: { mode: c0?.password_env ? "env" : "inline", value: "", env: c0?.password_env ?? "" },
    token: { mode: c0?.token_env ? "env" : "inline", value: "", env: c0?.token_env ?? "" },
    client_secret: { mode: c0?.client_secret_env ? "env" : "inline", value: "", env: c0?.client_secret_env ?? "" },
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tested, setTested] = useState<Discovery | null>(null);
  if (type === "file") return <SchemaFileForm existing={existing} onClose={onClose}
    onBack={existing ? undefined : () => setType("duckdb")} />;

  const file = FILE_TYPES.includes(type);
  const drivers = Object.fromEntries(meta.sources.map((s) => [s.source_type, s]));
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setTested(null); };
  const setSecret = (k: SecretKey) => (s: SecretState[SecretKey]) => { setSecrets({ ...secrets, [k]: s }); setTested(null); };
  const kept = (k: SecretKey) => !!existing?.secret_fields?.includes(k);
  const sfMethod = f.auth_method || "client_credentials";
  const snowMethod = f.auth_method || "password";

  const databases = file || isSaas(type) ? [] : f.database.split(",").map((d) => d.trim()).filter(Boolean);
  const secretFields = (keys: SecretKey[]) => {
    const out: Partial<Connection> = {};
    for (const k of keys) {
      const s = secrets[k];
      if (s.mode === "inline" && s.value) out[k] = s.value;
      if (s.mode === "env" && s.env.trim()) out[`${k}_env` as "password_env"] = s.env.trim();
    }
    return out;
  };
  const connection = (): Connection => {
    const opts = parseOptions(f.options);
    if (type === "salesforce") {
      const keys: SecretKey[] = sfMethod === "token" ? ["token"] : sfMethod === "refresh_token" ? ["token", "client_secret"]
        : sfMethod === "password" ? ["password", "client_secret"] : sfMethod === "client_credentials" ? ["client_secret"] : [];
      return { source_type: type, host: f.host.trim(), auth_method: sfMethod, options: opts,
        client_id: sfMethod === "token" ? null : f.client_id.trim() || null,
        username: ["password", "jwt"].includes(sfMethod) ? f.username.trim() || null : null,
        private_key_path: sfMethod === "jwt" ? f.private_key_path.trim() || null : null, ...secretFields(keys) };
    }
    if (type === "hubspot") {
      return { source_type: type, host: f.host.trim() || null, auth_method: "token", options: opts, ...secretFields(["token"]) };
    }
    if (mode === "url" && !file) return { source_type: type, url: f.url.trim(), options: opts };
    if (type === "snowflake") {
      if (f.warehouse.trim()) opts.warehouse = f.warehouse.trim();
      if (f.role.trim()) opts.role = f.role.trim();
      const keys: SecretKey[] = snowMethod === "password" || snowMethod === "keypair" ? ["password"] : snowMethod === "oauth" ? ["token"] : [];
      return { source_type: type, account: f.account.trim() || null, username: f.username.trim() || null,
        database: databases[0] || null, auth_method: snowMethod, options: opts,
        private_key_path: snowMethod === "keypair" ? f.private_key_path.trim() || null : null, ...secretFields(keys) };
    }
    return {
      source_type: type, options: opts,
      database: file ? f.database.trim() : databases[0] || null,
      host: file ? null : f.host.trim() || null,
      port: f.port ? Number(f.port) : null,
      username: f.username.trim() || null,
      ...secretFields(["password"]),
    };
  };
  const nameOk = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$/.test(name);
  const keepsSecret = !!existing?.secret_required && mode === "fields"
    && (existing.secret_fields ?? []).every((k) => k === "url" || (secrets[k as SecretKey]?.mode === "inline" && !secrets[k as SecretKey]?.value));

  const test = async () => {
    setBusy(true); setError(null); setTested(null);
    try {
      if (keepsSecret) setTested(await api.discover(project.id, existing!.spec.name));
      else setTested(await api.testConnection(connection()));
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };

  const saveSource = async () => {
    setBusy(true); setError(null);
    try {
      replace(await api.putSource(project.id, name, connection(), existing?.spec.options ?? {},
        databases.length > 1 ? databases : undefined));
      toast(databases.length > 1 ? `Added ${databases.length} sources` : existing ? `Saved ${name}` : `Added ${name}`);
      onClose();
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };

  const objCount = tested?.namespaces.reduce((n, ns) => n + ns.objects.length, 0) ?? 0;
  const noun = isSaas(type) ? "objects" : "tables and views";
  return (
    <Modal wide title={existing ? `Edit ${existing.spec.name}` : "Add a source"} onClose={onClose}
      footer={<>
        <button className="btn" onClick={test} disabled={busy}>{busy && !tested ? "Connecting…" : "Test connection"}</button>
        <span className="spacer" />
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn primary" onClick={saveSource} disabled={busy || !nameOk}>
          {existing ? "Save source" : databases.length > 1 ? `Add ${databases.length} sources` : "Add source"}</button>
      </>}>
      <div className="field">
        <span>Source type</span>
        <div className="type-groups">
          {GROUPS.map((g) => (
            <div className="type-group" key={g.label}>
              <span className="type-group-label">{g.label}</span>
              <div className="type-picker" role="group" aria-label={g.label}>
                {g.types.map((t) => (
                  <button key={t} type="button" aria-pressed={type === t} disabled={!!existing}
                    className={drivers[t]?.driver_installed ? "" : "missing"}
                    title={drivers[t]?.driver_installed ? "" : `Driver not installed: pip install ${drivers[t]?.install}`}
                    onClick={() => { setType(t); setTested(null); setF((x) => ({ ...x, auth_method: "" })); }}>{LABELS[t]}</button>
                ))}
              </div>
            </div>
          ))}
        </div>
        {!drivers[type]?.driver_installed && (
          <div className="notice warn">The {LABELS[type]} driver isn't installed on the server. Install it with <span className="mono">pip install {drivers[type]?.install}</span>.</div>
        )}
      </div>
      <label className="field">
        <span>Source name</span>
        <input className="input mono" value={name} disabled={!!existing} onChange={(e) => setName(e.target.value)}
          placeholder={type === "salesforce" ? "e.g. sfdc_prod" : type === "hubspot" ? "e.g. hubspot" : "e.g. demo_hospital"} aria-invalid={!!name && !nameOk} />
        <span className="hint">Short and unique in this project. Used to label its tables in every output; can't be changed later.</span>
      </label>

      {type === "salesforce" && <>
        <label className="field">
          <span>My Domain</span>
          <input className="input mono" value={f.host} onChange={set("host")} placeholder="acme.my.salesforce.com" />
          <span className="hint">From Setup › My Domain. A sandbox looks like acme--uat.sandbox.my.salesforce.com.</span>
        </label>
        <label className="field">
          <span>Login method</span>
          <select className="select" value={sfMethod} onChange={set("auth_method")} aria-label="Login method">
            {SF_METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <span className="hint">{{
            client_credentials: "Uses a connected app with the client credentials flow enabled and a run-as user with read access.",
            jwt: "Uses a connected app with a digital certificate; nothing secret is entered here, only the key file path on the server.",
            refresh_token: "Uses a refresh token issued to a connected app.",
            token: "Uses an existing access token, e.g. from `sf org display`. Tokens expire, so this suits one-off runs.",
            password: "Uses the OAuth username-password flow, which Salesforce is phasing out; prefer client credentials.",
          }[sfMethod]}</span>
        </label>
        {sfMethod !== "token" && (
          <label className="field"><span>Consumer key (client id)</span>
            <input className="input mono" value={f.client_id} onChange={set("client_id")} placeholder="3MVG9…" /></label>
        )}
        {sfMethod === "client_credentials" && <SecretField label="Consumer secret" envPlaceholder="SF_CLIENT_SECRET" keepHint={kept("client_secret")} state={secrets.client_secret} onChange={setSecret("client_secret")} />}
        {sfMethod === "token" && <SecretField label="Access token" envPlaceholder="SF_ACCESS_TOKEN" keepHint={kept("token")} state={secrets.token} onChange={setSecret("token")} />}
        {sfMethod === "refresh_token" && <>
          <SecretField label="Refresh token" envPlaceholder="SF_REFRESH_TOKEN" keepHint={kept("token")} state={secrets.token} onChange={setSecret("token")} />
          <SecretField label="Consumer secret (if the app requires it)" envPlaceholder="SF_CLIENT_SECRET" keepHint={kept("client_secret")} state={secrets.client_secret} onChange={setSecret("client_secret")} />
        </>}
        {(sfMethod === "password" || sfMethod === "jwt") && (
          <label className="field"><span>Username</span>
            <input className="input mono" value={f.username} onChange={set("username")} placeholder="integration@acme.com" /></label>
        )}
        {sfMethod === "password" && <>
          <SecretField label="Password" hint="Append the user's security token to the password." envPlaceholder="SF_PASSWORD" keepHint={kept("password")} state={secrets.password} onChange={setSecret("password")} />
          <SecretField label="Consumer secret" envPlaceholder="SF_CLIENT_SECRET" keepHint={kept("client_secret")} state={secrets.client_secret} onChange={setSecret("client_secret")} />
        </>}
        {sfMethod === "jwt" && (
          <label className="field"><span>Private key file on the server</span>
            <input className="input mono" value={f.private_key_path} onChange={set("private_key_path")} placeholder="/etc/schema-extractor/sfdc.key" /></label>
        )}
      </>}

      {type === "hubspot" && <>
        <SecretField label="Private app access token" envPlaceholder="HUBSPOT_TOKEN" keepHint={kept("token")} state={secrets.token} onChange={setSecret("token")}
          hint={<>Create one under Settings › Integrations › Private apps with read scopes for the objects you need, plus <span className="mono">crm.schemas.custom.read</span> for custom objects.</>} />
        <details>
          <summary className="small">Advanced</summary>
          <label className="field" style={{ marginTop: 8 }}><span>API base URL</span>
            <input className="input mono" value={f.host} onChange={set("host")} placeholder="https://api.hubapi.com" />
            <span className="hint">Leave blank unless you use a proxy.</span></label>
        </details>
      </>}

      {!file && !isSaas(type) && (
        <div className="row">
          <label className="check"><input type="radio" checked={mode === "fields"} onChange={() => setMode("fields")} /> Connection details</label>
          <label className="check"><input type="radio" checked={mode === "url"} onChange={() => setMode("url")} /> Connection URL</label>
        </div>
      )}

      {file ? (
        <label className="field">
          <span>Database file path on the server</span>
          <input className="input mono" value={f.database} onChange={set("database")}
            placeholder={type === "duckdb" ? "/Users/me/data/demo_hospital.duckdb" : "/Users/me/data/app.db"} />
          <span className="hint">Opened read-only.{meta.file_db_root ? ` Must be under ${meta.file_db_root}.` : ""}</span>
        </label>
      ) : isSaas(type) ? null : mode === "url" ? (
        <label className="field">
          <span>URL</span>
          <input className="input mono" value={f.url} onChange={set("url")}
            placeholder={type === "mongodb" ? "mongodb+srv://user:pass@cluster/db" : "postgresql+psycopg://user:pass@host:5432/db"} />
          <span className="hint">A password in the URL is held in memory only; the saved project keeps the URL with the password masked.</span>
        </label>
      ) : type === "snowflake" ? (
        <>
          <div className="grid2">
            <label className="field"><span>Account</span><input className="input mono" value={f.account} onChange={set("account")} placeholder="xy12345.ap-southeast-1" /></label>
            <label className="field"><span>User</span><input className="input mono" value={f.username} onChange={set("username")} placeholder="SVC_SCHEMA_READER" /></label>
          </div>
          <div className="grid3">
            <label className="field"><span>Database</span><input className="input mono" value={f.database} onChange={set("database")} placeholder="ANALYTICS, or several: CORE, MART" /></label>
            <label className="field"><span>Warehouse</span><input className="input mono" value={f.warehouse} onChange={set("warehouse")} placeholder="XS_WH" /></label>
            <label className="field"><span>Role</span><input className="input mono" value={f.role} onChange={set("role")} placeholder="SCHEMA_READER" /></label>
          </div>
          <label className="field">
            <span>Login method</span>
            <select className="select" value={snowMethod} onChange={set("auth_method")} aria-label="Login method">
              {SNOW_METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            {snowMethod === "externalbrowser" && <span className="hint">Opens a browser on the machine running this service, so it only suits a service on your own computer.</span>}
          </label>
          {snowMethod === "password" && <SecretField label="Password" envPlaceholder="SNOWFLAKE_PASSWORD" keepHint={kept("password")} state={secrets.password} onChange={setSecret("password")} />}
          {snowMethod === "keypair" && <>
            <label className="field"><span>Private key file on the server</span>
              <input className="input mono" value={f.private_key_path} onChange={set("private_key_path")} placeholder="/etc/schema-extractor/rsa_key.p8" /></label>
            <SecretField label="Key passphrase (if the key is encrypted)" envPlaceholder="SNOWFLAKE_KEY_PASSPHRASE" keepHint={kept("password")} state={secrets.password} onChange={setSecret("password")} />
          </>}
          {snowMethod === "oauth" && <SecretField label="OAuth access token" envPlaceholder="SNOWFLAKE_TOKEN" keepHint={kept("token")} state={secrets.token} onChange={setSecret("token")} />}
        </>
      ) : (
        <>
          <div className="grid3">
            <label className="field"><span>Host</span><input className="input mono" value={f.host} onChange={set("host")} placeholder="db.internal" /></label>
            <label className="field"><span>Port</span><input className="input mono" value={f.port} onChange={set("port")} placeholder={String(PORTS[type] ?? "")} inputMode="numeric" /></label>
            <label className="field"><span>User</span><input className="input mono" value={f.username} onChange={set("username")} /></label>
          </div>
          <label className="field">
            <span>Database{type === "mongodb" ? " (optional)" : ""}</span>
            <input className="input mono" value={f.database} onChange={set("database")} placeholder="crm, or several: finance, inventory" />
            <span className="hint">{existing ? "One database per source." : "Several names separated by commas add one source per database."}</span>
          </label>
          <SecretField label="Password" envPlaceholder="CRM_PG_PASSWORD" keepHint={kept("password")} state={secrets.password} onChange={setSecret("password")} />
        </>
      )}
      {!file && (
        <label className="field">
          <span>{isSaas(type) ? "Options (optional)" : "Driver options (optional)"}</span>
          <textarea className="textarea mono" rows={2} value={f.options} onChange={set("options")}
            placeholder={type === "salesforce" ? "api_version=v62.0\nfield_descriptions=false" : type === "oracle" ? "service_name=ORCLPDB1"
              : type === "hubspot" ? "" : type === "snowflake" ? "schema=PUBLIC" : "sslmode=require"} />
          <span className="hint">One key=value per line.</span>
        </label>
      )}
      {error && <div className="notice error">{error}</div>}
      {tested && (
        <div className="notice ok">
          Connected{tested.database ? ` to ${tested.database}` : ""}{tested.server_version ? ` (${typeLabel(tested.source_type)} ${tested.server_version})` : ""}:
          {" "}{isSaas(type) ? "" : `${tested.namespaces.length} schema${tested.namespaces.length === 1 ? "" : "s"}, `}{objCount} {noun}.
        </div>
      )}
    </Modal>
  );
}
