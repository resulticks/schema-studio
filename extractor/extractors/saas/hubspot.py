"""HubSpot CRM: objects, properties and associations through the CRM v3/v4 APIs.

Authentication: a private app access token (Settings > Integrations > Private apps) with read scopes
for the objects you want, plus `crm.schemas.custom.read` for custom objects.

Each object (contacts, companies, deals, tickets, ... and custom objects) becomes a table in
namespace "crm"; each property a column, with the property label as business name, its description
as comment, its group and field type in extras and dropdown options in extras["allowed_values"].
Associations between objects are many-to-many in HubSpot, so they are recorded as relationships
(with their labels) rather than foreign keys.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from typing import Any

from ...config import get_settings
from ...models import (
    Column, DatabaseSchema, DiscoveredNamespace, DiscoveredObject, DiscoveryResult, Index, Namespace, Relationship,
    SourceType, Table,
)
from ..base import BaseExtractor, ExtractionError
from .http import ApiClient, ApiError, AuthError, normalize_base

log = logging.getLogger(__name__)

NAMESPACE = "crm"
# (name used in URLs and as table name, label, selected by default)
STANDARD_OBJECTS = [
    ("contacts", "Contacts", True), ("companies", "Companies", True), ("deals", "Deals", True),
    ("tickets", "Tickets", True), ("products", "Products", True), ("line_items", "Line items", True),
    ("quotes", "Quotes", False), ("leads", "Leads", False), ("calls", "Calls", False), ("emails", "Emails", False),
    ("meetings", "Meetings", False), ("notes", "Notes", False), ("tasks", "Tasks", False),
    ("communications", "Communications", False), ("postal_mail", "Postal mail", False),
    ("goal_targets", "Goals", False), ("invoices", "Invoices", False), ("subscriptions", "Subscriptions", False),
    ("payments", "Payments", False), ("orders", "Orders", False), ("carts", "Carts", False),
]
SQL_TYPES = {"number": "DECIMAL(38,9)", "date": "DATE", "datetime": "TIMESTAMP", "bool": "BOOLEAN",
             "enumeration": "VARCHAR(1000)", "phone_number": "VARCHAR(50)", "object_coordinates": "VARCHAR(100)",
             "json": "TEXT"}
GENERIC = {"number": "NUMERIC", "date": "DATE", "datetime": "DATETIME", "bool": "BOOLEAN", "enumeration": "ENUM",
           "json": "JSON"}


class HubSpotExtractor(BaseExtractor):
    system_namespaces: set[str] = set()

    def __init__(self, connection, options):
        super().__init__(connection, options)
        s = get_settings()
        self.base = normalize_base(connection.host or s.hubspot_base_url)
        self.concurrency = min(s.saas_concurrency, 4)       # private apps: ~100 requests / 10 s

    def _client(self) -> ApiClient:
        token = self.connection.resolve_secret("token")
        if not token:
            raise ExtractionError("HubSpot needs a private app access token")
        return ApiClient(self.base, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                         service="HubSpot")

    def _objects(self, api: ApiClient) -> tuple[list[dict], str | None]:
        """[{name, type_id, label, custom, default}] plus the portal id if available."""
        try:
            info = api.get("/account-info/v3/details")
        except ApiError as exc:
            if exc.status == 401:
                raise AuthError("HubSpot rejected the access token (401). Check it hasn't been rotated.") from exc
            info = None
        portal = str(info.get("portalId")) if info and info.get("portalId") else None
        out = [{"name": n, "type_id": n, "label": label, "custom": False, "default": d} for n, label, d in STANDARD_OBJECTS]
        try:
            schemas = api.get("/crm/v3/schemas").get("results", [])
            for sc in schemas:
                out.append({"name": sc["name"], "type_id": sc.get("objectTypeId") or sc.get("fullyQualifiedName"),
                            "label": (sc.get("labels") or {}).get("plural") or sc["name"], "custom": True,
                            "default": True, "description": sc.get("description"),
                            "primary": sc.get("primaryDisplayProperty")})
        except ApiError as exc:
            if exc.status in (401, 403):
                self.warn("Custom objects not listed: the token needs the crm.schemas.custom.read scope")
            else:
                raise
        return out, portal

    def discover(self) -> DiscoveryResult:
        with self._client() as api:
            objs, portal = self._objects(api)
        items = [DiscoveredObject(name=o["name"], label=o["label"], kind="custom_object" if o["custom"] else "object",
                                  selected_by_default=o["default"]) for o in objs]
        return DiscoveryResult(source_type=SourceType.HUBSPOT, database=f"HubSpot portal {portal}" if portal else "HubSpot",
                               server_version="CRM v3", namespaces=[DiscoveredNamespace(name=NAMESPACE, objects=items)],
                               warnings=self.warnings)

    def _properties(self, api: ApiClient, obj: dict) -> list[dict] | None:
        try:
            return api.get(f"/crm/v3/properties/{obj['type_id']}", params={"archived": "false"}).get("results", [])
        except ApiError as exc:
            if exc.status in (400, 403, 404):
                why = "the token lacks read access (scope)" if exc.status == 403 else "not available on this portal"
                self.warn(f"Skipped {obj['name']}: {why}")
                return None
            raise

    def _associations(self, api: ApiClient, a: dict, b: dict) -> list[str] | None:
        try:
            res = api.get(f"/crm/v4/associations/{a['type_id']}/{b['type_id']}/labels", ok404=True)
        except ApiError as exc:
            if exc.status in (400, 403):
                return None
            raise
        if not res or not res.get("results"):
            return None
        return sorted({r.get("label") or "Unlabelled" for r in res["results"]})

    def extract(self) -> DatabaseSchema:
        with self._client() as api:
            objs, portal = self._objects(api)
            if self.options.tables is None and not self.options.include_tables:
                chosen = [o for o in objs if o["default"] and self.table_allowed(o["name"], NAMESPACE)]
            else:
                chosen = [o for o in objs if self.table_allowed(o["name"], NAMESPACE)]
            if not chosen:
                raise ExtractionError("No HubSpot objects matched the selection")
            with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
                props = list(pool.map(lambda o: self._properties(api, o), chosen))
            present = [(o, p) for o, p in zip(chosen, props) if p is not None]
            pairs = list(combinations([o for o, _ in present], 2))
            with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
                links = list(pool.map(lambda ab: self._associations(api, *ab), pairs))
        tables = {o["name"]: self._table(o, p) for o, p in present}
        for (a, b), labels in zip(pairs, links):
            if labels:
                tables[a["name"]].relationships.append(Relationship(target_schema=NAMESPACE, target_table=b["name"],
                                                                    labels=labels))
                tables[b["name"]].relationships.append(Relationship(target_schema=NAMESPACE, target_table=a["name"],
                                                                    labels=labels))
        return DatabaseSchema(source_type=SourceType.HUBSPOT, database=f"HubSpot portal {portal}" if portal else "HubSpot",
                              server_version="CRM v3", default_namespace=NAMESPACE,
                              namespaces=[Namespace(name=NAMESPACE, tables=list(tables.values()))], warnings=self.warnings)

    @staticmethod
    def _table(obj: dict, props: list[dict]) -> Table:
        props = sorted(props, key=lambda p: (p.get("name") != "hs_object_id", not p.get("hubspotDefined", False),
                                             (p.get("groupName") or ""), p.get("displayOrder", 0), p["name"]))
        cols = []
        idx = []
        for i, p in enumerate(props, 1):
            t, ft = p.get("type", "string"), p.get("fieldType", "")
            extras: dict[str, Any] = {"hubspot_type": t, "field_type": ft, "group": p.get("groupName"),
                                      "sql_type": SQL_TYPES.get(t, "VARCHAR(65535)" if ft == "textarea" else "VARCHAR(1000)")}
            if p.get("hubspotDefined") is False:
                extras["custom"] = True
            if p.get("calculated"):
                extras["calculated"] = True
            if (p.get("modificationMetadata") or {}).get("readOnlyValue"):
                extras["read_only"] = True
            if p.get("referencedObjectType"):
                extras["references"] = p["referencedObjectType"]
            values = [o["value"] for o in p.get("options") or [] if not o.get("hidden")]
            if values:
                extras["allowed_values"] = values[:500]
            data_type = t if not ft or ft in (t, "text") else f"{t} ({ft})"
            cols.append(Column(name=p["name"], ordinal=i, data_type=data_type, generic_type=GENERIC.get(t, "STRING"),
                               nullable=p["name"] != "hs_object_id", comment=p.get("description") or None,
                               business_name=p.get("label"), extras=extras))
            if p.get("hasUniqueValue"):
                idx.append(Index(name=f"{obj['name']}.{p['name']}", columns=[p["name"]], unique=True))
        return Table(name=obj["name"], business_name=obj.get("label"), comment=obj.get("description"), columns=cols,
                     primary_key=["hs_object_id"] if any(c.name == "hs_object_id" for c in cols) else [], indexes=idx,
                     extras={"object_type_id": obj["type_id"], "custom": obj["custom"],
                             **({"primary_display_property": obj["primary"]} if obj.get("primary") else {})})
