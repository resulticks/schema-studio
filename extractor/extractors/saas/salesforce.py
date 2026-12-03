"""Salesforce: objects, fields, lookups and picklists through the REST describe API.

Each queryable sObject becomes a table in namespace "sobjects"; each field a column with the field
label as business name, help text / field description as comment, lookups as foreign keys to Id,
and picklist values in extras["allowed_values"]. Object and field descriptions written by admins
come from the Tooling API when the user may read it (otherwise a warning, nothing fails).

Login methods (auth_method):
  client_credentials  connected app with the client-credentials flow (recommended for servers)
  token               an existing access token (e.g. `sf org display`); host = instance/My Domain
  refresh_token       refresh token + client id (+ secret)
  password            username + password (append the security token) + client id/secret
  jwt                 JWT bearer: username + client id + private key; no secret stored at all
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ...config import get_settings
from ...models import (
    Column, DatabaseSchema, DiscoveredNamespace, DiscoveredObject, DiscoveryResult, ForeignKey, Index, Namespace,
    SourceType, Table,
)
from ..base import BaseExtractor, DriverNotInstalledError, ExtractionError
from .http import ApiClient, ApiError, AuthError, normalize_base

log = logging.getLogger(__name__)

NAMESPACE = "sobjects"
CORE_OBJECTS = ["Account", "Contact", "Lead", "Opportunity", "OpportunityLineItem", "OpportunityContactRole",
                "Case", "Campaign", "CampaignMember", "Contract", "Order", "OrderItem", "Product2", "Pricebook2",
                "PricebookEntry", "Quote", "QuoteLineItem", "Task", "Event", "User", "Asset", "Entitlement",
                "Individual", "RecordType"]
NOISE_SUFFIXES = ("Share", "History", "Feed", "ChangeEvent", "__Tag", "__hd", "__e", "__x", "__b", "__xo")
SQL_TYPES = {
    "id": "VARCHAR(18)", "reference": "VARCHAR(18)", "boolean": "BOOLEAN", "date": "DATE", "datetime": "TIMESTAMP",
    "time": "TIME", "int": "INTEGER", "long": "BIGINT", "base64": "BLOB", "address": "VARCHAR(1000)",
    "location": "VARCHAR(100)", "anyType": "VARCHAR(4000)", "multipicklist": "VARCHAR(4099)",
}
GENERIC = {"id": "STRING", "reference": "STRING", "boolean": "BOOLEAN", "date": "DATE", "datetime": "DATETIME",
           "time": "TIME", "int": "INTEGER", "long": "BIGINT", "double": "FLOAT", "currency": "NUMERIC",
           "percent": "NUMERIC", "base64": "BINARY", "address": "JSON", "location": "JSON"}


def _native_type(f: dict) -> str:
    t = f.get("type", "string")
    if t in ("string", "textarea", "email", "phone", "url", "picklist", "combobox", "encryptedstring") and f.get("length"):
        return f"{t}({f['length']})"
    if t in ("currency", "double", "percent") and f.get("precision"):
        return f"{t}({f['precision']},{f.get('scale') or 0})"
    return t


def _sql_type(f: dict) -> str:
    t = f.get("type", "string")
    if t in SQL_TYPES:
        return SQL_TYPES[t]
    if t in ("currency", "double", "percent"):
        p, sc = f.get("precision") or 18, f.get("scale") or 0
        return f"DECIMAL({p},{sc})"
    if t == "textarea" and (f.get("length") or 0) > 4000:
        return "TEXT"
    return f"VARCHAR({f.get('length') or 255})"


class SalesforceExtractor(BaseExtractor):
    system_namespaces: set[str] = set()

    def __init__(self, connection, options):
        super().__init__(connection, options)
        s = get_settings()
        self.version = connection.options.get("api_version") or s.salesforce_api_version
        if not self.version.startswith("v"):
            self.version = "v" + self.version
        self.concurrency = s.saas_concurrency
        self.api: ApiClient | None = None

    # ------------------------------------------------------------------ login
    def _login(self) -> ApiClient:
        c = self.connection
        host = normalize_base(c.host)  # type: ignore[arg-type]
        method = c.auth_method or "client_credentials"
        if method == "token":
            token = c.resolve_secret("token")
            if not token:
                raise ExtractionError("Salesforce token login needs an access token")
            instance = host
        else:
            form: dict[str, str] = {"client_id": c.client_id or ""}
            secret = c.resolve_secret("client_secret")
            if method == "client_credentials":
                if not secret:
                    raise ExtractionError("Client-credentials login needs the connected app's client secret")
                form.update(grant_type="client_credentials", client_secret=secret)
            elif method == "refresh_token":
                form.update(grant_type="refresh_token", refresh_token=c.resolve_secret("token") or "")
                if secret:
                    form["client_secret"] = secret
            elif method == "password":
                form.update(grant_type="password", username=c.username or "", password=c.resolve_password() or "")
                if secret:
                    form["client_secret"] = secret
            elif method == "jwt":
                form = {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": self._jwt(host)}
            with ApiClient(host, service="Salesforce login") as login:
                try:
                    data = login.post("/services/oauth2/token", data=form)
                except ApiError as exc:
                    if exc.status in (400, 401, 403):
                        raise AuthError(f"Salesforce rejected the login ({method}): {str(exc).split(': ', 2)[-1]}") from exc
                    raise
            token, instance = data["access_token"], data.get("instance_url") or host
        api = ApiClient(normalize_base(instance), headers={"Authorization": f"Bearer {token}",
                                                           "Accept": "application/json"}, service="Salesforce")
        return api

    def _jwt(self, host: str) -> str:
        try:
            import jwt  # PyJWT
        except ImportError as exc:
            raise DriverNotInstalledError("salesforce (JWT)", "pyjwt cryptography") from exc
        c = self.connection
        from pathlib import Path
        try:
            key = Path(c.private_key_path).expanduser().read_text()  # type: ignore[arg-type]
        except OSError as exc:
            raise ExtractionError(f"Can't read private key: {exc.strerror}") from exc
        aud = c.options.get("audience") or ("https://test.salesforce.com" if ".sandbox." in host or "--" in host
                                            else "https://login.salesforce.com")
        claims = {"iss": c.client_id, "sub": c.username, "aud": aud, "exp": int(time.time()) + 180}
        return jwt.encode(claims, key, algorithm="RS256")

    def _data(self, path: str, **kw) -> Any:
        assert self.api is not None
        return self.api.get(f"/services/data/{self.version}{path}", **kw)

    # ------------------------------------------------------------------ listing
    def _global(self) -> list[dict]:
        objs = self._data("/sobjects")["sobjects"]
        keep = []
        for o in objs:
            name = o["name"]
            if not o.get("queryable") or o.get("deprecatedAndHidden"):
                continue
            if name.endswith(NOISE_SUFFIXES) and not name.endswith("__c"):
                continue
            keep.append(o)
        return keep

    @staticmethod
    def _default(o: dict) -> bool:
        return o["name"] in CORE_OBJECTS or (o.get("custom") and o["name"].endswith("__c"))

    def discover(self) -> DiscoveryResult:
        self.api = self._login()
        try:
            objs = self._global()
            org = self._org_name()
        finally:
            self.api.close()
        items = [DiscoveredObject(name=o["name"], label=o.get("label"),
                                  kind="custom_object" if o.get("custom") else "object",
                                  selected_by_default=self._default(o))
                 for o in sorted(objs, key=lambda o: (not self._default(o), o["name"].lower()))]
        return DiscoveryResult(source_type=SourceType.SALESFORCE, database=org, server_version=f"API {self.version}",
                               namespaces=[DiscoveredNamespace(name=NAMESPACE, objects=items)], warnings=self.warnings)

    def _org_name(self) -> str | None:
        try:
            rows = self._data("/query", params={"q": "SELECT Name FROM Organization LIMIT 1"})["records"]
            return rows[0]["Name"] if rows else None
        except ExtractionError:
            return None

    # ------------------------------------------------------------------ extraction
    def _selected(self, objs: list[dict]) -> list[dict]:
        if self.options.tables is None and not self.options.include_tables:
            return [o for o in objs if self._default(o) and self.table_allowed(o["name"], NAMESPACE)]
        return [o for o in objs if self.table_allowed(o["name"], NAMESPACE)]

    def _describe(self, name: str) -> dict | None:
        try:
            return self._data(f"/sobjects/{name}/describe")
        except ApiError as exc:
            if exc.status in (403, 404):
                self.warn(f"Skipped {name}: the connected user can't see this object (HTTP {exc.status}); "
                          "check its object permissions or profile")
            else:
                self.warn(f"Could not describe {name}: {exc}")
            return None
        except ExtractionError as exc:
            self.warn(f"Could not describe {name}: {exc}")
            return None

    def _tooling_descriptions(self, names: list[str]) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
        """Admin-written descriptions of objects and fields (Tooling API; optional)."""
        objects, fields = {}, {}
        if self.connection.options.get("field_descriptions", "true").lower() in ("false", "0", "no"):
            return objects, fields
        path = f"/services/data/{self.version}/tooling/query"
        assert self.api is not None
        try:
            for i in range(0, len(names), 25):
                chunk = ", ".join(f"'{n}'" for n in names[i:i + 25])
                q = f"SELECT QualifiedApiName, Description FROM EntityDefinition WHERE QualifiedApiName IN ({chunk})"
                for r in self.api.get(path, params={"q": q}).get("records", []):
                    if r.get("Description"):
                        objects[r["QualifiedApiName"]] = r["Description"]
                q = ("SELECT EntityDefinition.QualifiedApiName, QualifiedApiName, Description FROM FieldDefinition "
                     f"WHERE EntityDefinition.QualifiedApiName IN ({chunk})")
                res = self.api.get(path, params={"q": q})
                while True:
                    for r in res.get("records", []):
                        if r.get("Description"):
                            ent = (r.get("EntityDefinition") or {}).get("QualifiedApiName")
                            fields[(ent, r["QualifiedApiName"])] = r["Description"]
                    if res.get("done", True) or not res.get("nextRecordsUrl"):
                        break
                    res = self.api.get(res["nextRecordsUrl"])
        except ExtractionError as exc:
            self.warn(f"Object and field descriptions not read (needs 'View Setup and Configuration'): {exc}")
        return objects, fields

    def extract(self) -> DatabaseSchema:
        self.api = self._login()
        try:
            objs = self._global()
            chosen = self._selected(objs)
            if not chosen:
                raise ExtractionError("No Salesforce objects matched the selection")
            with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
                described = list(pool.map(self._describe, [o["name"] for o in chosen]))
            obj_desc, field_desc = self._tooling_descriptions([o["name"] for o in chosen])
            org = self._org_name()
        finally:
            self.api.close()
        names = {o["name"] for o in chosen}
        tables = [self._table(d, names, obj_desc, field_desc) for d in described if d]
        return DatabaseSchema(source_type=SourceType.SALESFORCE, database=org or normalize_base(self.connection.host),
                              server_version=f"API {self.version}", default_namespace=NAMESPACE,
                              namespaces=[Namespace(name=NAMESPACE, tables=sorted(tables, key=lambda t: t.name))],
                              warnings=self.warnings)

    def _table(self, d: dict, selected: set[str], obj_desc: dict, field_desc: dict) -> Table:
        name = d["name"]
        cols, fks, idx = [], [], []
        for i, f in enumerate(d.get("fields", []), 1):
            t = f.get("type", "string")
            extras: dict[str, Any] = {"sf_type": t, "sql_type": _sql_type(f)}
            if f.get("custom"):
                extras["custom"] = True
            if f.get("calculated") and f.get("calculatedFormula"):
                extras["formula"] = f["calculatedFormula"][:2000]
            if f.get("externalId"):
                extras["external_id"] = True
            if f.get("inlineHelpText"):
                extras["help_text"] = f["inlineHelpText"]
            if f.get("compoundFieldName"):
                extras["part_of"] = f["compoundFieldName"]
            values = [p["value"] for p in f.get("picklistValues") or [] if p.get("active", True)]
            if values:
                extras["allowed_values"] = values[:500]
            refs = f.get("referenceTo") or []
            if refs:
                extras["reference_to"] = refs
                if f.get("relationshipName"):
                    extras["relationship_name"] = f["relationshipName"]
            default = f.get("defaultValueFormula") or (None if f.get("defaultValue") in (None, "") else str(f["defaultValue"]))
            cols.append(Column(
                name=f["name"], ordinal=i, data_type=_native_type(f), generic_type=GENERIC.get(t, "STRING"),
                nullable=bool(f.get("nillable", True)) and t != "id", default=default,
                autoincrement=True if f.get("autoNumber") else None,
                comment=field_desc.get((name, f["name"])) or f.get("inlineHelpText"),
                business_name=f.get("label"), extras=extras))
            for target in refs:
                if target in selected:
                    fks.append(ForeignKey(name=f"{name}.{f['name']}->{target}" if len(refs) > 1 else
                                          (f.get("relationshipName") or None),
                                          columns=[f["name"]], referred_schema=NAMESPACE, referred_table=target,
                                          referred_columns=["Id"]))
            if f.get("unique") or f.get("externalId"):
                idx.append(Index(name=f"{name}.{f['name']}", columns=[f["name"]], unique=bool(f.get("unique"))))
        extras = {k: d.get(k) for k in ("labelPlural", "keyPrefix", "custom", "createable", "updateable", "deletable")
                  if d.get(k) is not None}
        return Table(name=name, comment=obj_desc.get(name), business_name=d.get("label"), columns=cols,
                     primary_key=["Id"] if any(c.name == "Id" for c in cols) else [], foreign_keys=fks,
                     indexes=idx, extras=extras)
