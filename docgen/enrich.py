"""Generate business names, descriptions, domains and PII categories for every table and column."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

from .config import Settings
from .inference import related_table_names
from .llm import LLMClient, LLMError, make_client
from .models import PII_CATEGORIES, SOURCE_LABELS, DatabaseSchema, DocumentOptions, Namespace, Provider, Table
from .naming import describe_column, describe_table, fk_business_name, humanize, pii_guess

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a senior data architect writing a data dictionary for business users and analysts.
You receive one database table (physical names, types, keys, relationships, and any existing comments) and
must propose a business-friendly name and a concise description for the table and for each column.

Rules:
- Infer meaning from the physical names, abbreviations, data types, keys, related tables and the domain context.
- Expand abbreviations when you are confident (e.g. "adm_dt" -> "Admission Date").
- If the meaning is uncertain, say "Likely ..." instead of inventing specifics. Never invent values, codes or business rules.
- Do not merely restate the data type.
- Table description: 1-2 sentences, at most 40 words, saying what one row represents and how it is used.
- Column description: one sentence, at most 25 words.
- domain: a short subject area for the table (e.g. "Billing", "Patient Care", "Master Data").
- pii_category: one of none, direct_identifier, quasi_identifier, contact, financial, health, sensitive.
- If a column has an existing description, keep its meaning and improve wording only.
- Items marked "curated": true were written by a person; treat them as authoritative context and keep them consistent.
- source_system tells you the platform (e.g. Salesforce, HubSpot); use its standard object and field semantics.
- allowed_values are the picklist values defined in the source; use them to explain the column, do not invent others.
- classification and tags are data-governance labels set by the owner; let them inform pii_category.
- Return every column listed, exactly once, using the exact physical column name.
- Write descriptions in {language}.

Reply with ONLY a JSON object of this shape:
{{"table": {{"business_name": "...", "description": "...", "domain": "..."}},
  "columns": [{{"name": "<exact column name>", "business_name": "...", "description": "...", "pii_category": "..."}}]}}"""

ProgressFn = Callable[[int, int], Any]


def _fk_target(t: Table, column: str) -> str | None:
    for fk in t.foreign_keys:
        if column in fk.columns:
            return fk.referred_table
    return None


KNOWN = ("source", "curated")
CLASS_TO_PII = {"financial": "financial", "pci": "financial", "health": "health", "phi": "health",
                "sensitive pii": "sensitive", "pii": "direct_identifier"}


def _known(obj) -> dict:
    """Existing documentation to send as context; curated text is flagged so the model defers to it."""
    out = {}
    if obj.description and obj.description_source in KNOWN:
        out["existing_description"] = obj.description
    if obj.business_name and obj.name_source == "curated":
        out["business_name"] = obj.business_name
    if (obj.description_source == "curated") or (obj.name_source == "curated"):
        out["curated"] = True
    if obj.classification:
        out["classification"] = obj.classification
    if obj.tags:
        out["tags"] = obj.tags
    return out


def _table_payload(schema: DatabaseSchema, ns: Namespace, t: Table, columns, other_tables: list[str],
                   opts: DocumentOptions) -> str:
    fk_by_col = {c: f"{fk.referred_table}.{fk.referred_columns[i] if i < len(fk.referred_columns) else '?'}"
                 for fk in t.foreign_keys for i, c in enumerate(fk.columns)}
    stype = (schema.source_type_of(ns) or "").lower()
    payload = {
        "database": schema.database,
        **({"source": ns.source} if ns.source else {}),
        **({"source_system": SOURCE_LABELS.get(stype, stype)} if stype and stype not in ("json", "markdown", "dbml", "csv")
           else {}),
        "domain_context": opts.domain_hint,
        "other_tables_in_source" if ns.source else "other_tables_in_database": other_tables,
        "table": {
            "name": t.name,
            "schema": schema.schema_label(ns) or None,
            "kind": "view" if t.is_view else "table",
            **_known(t),
            "primary_key": t.primary_key,
            "related_tables": related_table_names(schema, t),
            **({"associations": [f"{r.target_table} ({', '.join(r.labels)})" for r in t.relationships]}
               if t.relationships else {}),
            "columns": [
                {"name": c.name, "type": c.data_type, "nullable": c.nullable,
                 **({"primary_key": True} if c.name in t.primary_key else {}),
                 **({"references": fk_by_col[c.name]} if c.name in fk_by_col else {}),
                 **({"allowed_values": c.extras["allowed_values"][:25]} if c.extras.get("allowed_values") else {}),
                 **_known(c)}
                for c in columns
            ],
        },
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


def _replaceable(obj, overwrite: bool) -> bool:
    """Curated text is never replaced; source comments only with overwrite; generated text always."""
    if not obj.description:
        return True
    if obj.description_source == "curated":
        return False
    if obj.description_source == "source":
        return overwrite
    return obj.description_source in ("heuristic", None) or overwrite


def apply_heuristics(t: Table, overwrite: bool) -> None:
    """Fill any gaps with rule-based names/descriptions."""
    if not t.business_name:
        t.business_name, t.name_source = humanize(t.name), "heuristic"
    if not t.description or (overwrite and t.description_source not in ("llm", "curated")):
        t.description, t.description_source = describe_table(t.name), "heuristic"
    for c in t.columns:
        if not c.business_name:
            target = _fk_target(t, c.name)
            c.business_name = (fk_business_name(c.name, target) if target else None) or humanize(c.name)
            c.name_source = "heuristic"
        if not c.description or (overwrite and c.description_source not in ("llm", "curated")):
            c.description = describe_column(c.name, t.name, c.name in t.primary_key, _fk_target(t, c.name))
            c.description_source = "heuristic"
        if (not c.pii_category or c.pii_category == "none") and c.classification:
            c.pii_category = CLASS_TO_PII.get(c.classification.lower(), c.pii_category)
        if not c.pii_category:
            c.pii_category = pii_guess(c.business_name)


def _merge(t: Table, result: dict[str, Any], overwrite: bool, first_chunk: bool) -> int:
    if first_chunk and isinstance(result.get("table"), dict):
        info = result["table"]
        if info.get("business_name") and t.name_source != "curated":
            t.business_name, t.name_source = info["business_name"].strip(), "llm"
        t.domain = info.get("domain") or t.domain
        if info.get("description") and _replaceable(t, overwrite):
            t.description, t.description_source = info["description"].strip(), "llm"
    matched = 0
    by_name = {c.name.lower(): c for c in t.columns}
    for item in result.get("columns") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        col = by_name.get(str(item["name"]).lower())
        if col is None:
            continue
        matched += 1
        if item.get("business_name") and col.name_source != "curated":
            col.business_name, col.name_source = str(item["business_name"]).strip(), "llm"
        if item.get("description") and _replaceable(col, overwrite):
            col.description, col.description_source = item["description"].strip(), "llm"
        pii = str(item.get("pii_category") or "").strip().lower()
        col.pii_category = pii if pii in PII_CATEGORIES else (col.pii_category or None)
    return matched


async def _document_table(client: LLMClient, schema, ns, t, other_tables, opts, settings, sem) -> str | None:
    size = settings.max_columns_per_call
    chunks = [t.columns[i:i + size] for i in range(0, len(t.columns), size)] or [[]]
    async with sem:
        try:
            for i, chunk in enumerate(chunks):
                user = _table_payload(schema, ns, t, chunk, other_tables, opts)
                result = await client.complete_json(SYSTEM_PROMPT.format(language=opts.language), user)
                if not isinstance(result, dict):
                    raise LLMError("response is not a JSON object")
                matched = _merge(t, result, opts.overwrite_existing_descriptions, i == 0)
                if matched < len(chunk):
                    log.info("%s: LLM returned %d/%d columns; rest filled heuristically", t.name, matched, len(chunk))
            return None
        except (LLMError, json.JSONDecodeError, KeyError, TypeError) as exc:
            return f"LLM failed for {ns.name + '.' if ns.name else ''}{t.name}: {exc}; used heuristics"


async def document_schema(schema: DatabaseSchema, opts: DocumentOptions, settings: Settings,
                          progress: ProgressFn | None = None, http=None) -> DatabaseSchema:
    tables = schema.all_tables()
    total = len(tables)
    if progress:
        progress(0, total)
    model_used = None
    if opts.provider != Provider.HEURISTIC:
        client = make_client(opts.provider, settings, opts.model, http)
        model_used = client.model
        by_source: dict[str | None, list[str]] = {}      # context stays within the table's own source
        for ns, t in tables:
            by_source.setdefault(ns.source, []).append(t.name)
        sem = asyncio.Semaphore(settings.llm_concurrency)
        done = 0

        async def run(ns, t):
            nonlocal done
            other = [n for n in by_source[ns.source][: settings.max_tables_in_context + 1] if n != t.name]
            warning = await _document_table(client, schema, ns, t, other[: settings.max_tables_in_context],
                                            opts, settings, sem)
            done += 1
            if progress:
                progress(done, total)
            return warning

        async with client:
            warnings = await asyncio.gather(*(run(ns, t) for ns, t in tables))
        schema.warnings.extend(w for w in warnings if w)
    for _, t in tables:
        apply_heuristics(t, overwrite=False)
    if progress:
        progress(total, total)
    schema.documentation = {"provider": opts.provider.value, "model": model_used,
                            "domain_hint": opts.domain_hint, "language": opts.language}
    schema.touch_documented()
    return schema
