"""Infer missing primary keys and foreign keys from naming conventions."""
from __future__ import annotations

import re

from .models import DatabaseSchema, ForeignKey, Table
from .naming import ABBREVIATIONS, singular

GENERIC = {"id", "code", "name", "type", "status", "description", "value", "key", "date", "created_at",
           "updated_at", "created_by", "updated_by", "modified_by", "version", "seq", "no", "number"}
ID_SUFFIX = re.compile(r"^(?P<base>.+?)[_ ]?(id|key|no|code|nbr|num)$", re.I)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


# Sources whose metadata already declares every relationship (Salesforce lookups are exact).
COMPLETE_METADATA = {"salesforce"}


def infer_primary_keys(schema: DatabaseSchema) -> int:
    count = 0
    for ns, t in schema.all_tables():
        if schema.source_type_of(ns) in COMPLETE_METADATA:
            continue
        if t.primary_key or t.is_view or not t.columns:
            continue
        candidates = {"id", f"{singular(t.name)}id", f"{_norm(t.name)}id"}
        hit = next((c for c in t.columns if _norm(c.name) in candidates), None)
        if hit:
            t.primary_key, t.primary_key_inferred = [hit.name], True
            count += 1
    return count


def infer_foreign_keys(schema: DatabaseSchema) -> int:
    """Infer FKs inside each source separately: two systems never share keys by naming accident."""
    groups: dict[str | None, list[tuple]] = {}
    for ns, t in schema.all_tables():
        if not t.is_view and schema.source_type_of(ns) not in COMPLETE_METADATA:
            groups.setdefault(ns.source, []).append((ns, t))
    return sum(_infer_group(tables) for tables in groups.values())


def _infer_group(tables: list[tuple]) -> int:
    # lookup by normalized singular/plural table name
    by_name: dict[str, list[tuple]] = {}
    for ns, t in tables:
        for key in {_norm(t.name), _norm(singular(t.name)), _norm(t.name.split("_")[-1])}:
            by_name.setdefault(key, []).append((ns, t))
    # single-column PK names that are specific enough to identify a table (e.g. patient_no)
    pk_names: dict[str, list[tuple]] = {}
    for ns, t in tables:
        if len(t.primary_key) == 1 and _norm(t.primary_key[0]) not in {_norm(g) for g in GENERIC}:
            pk_names.setdefault(_norm(t.primary_key[0]), []).append((ns, t))

    added = 0
    for ns, t in tables:
        covered = {c.lower() for fk in t.foreign_keys for c in fk.columns}
        for col in t.columns:
            if col.name.lower() in covered or (t.primary_key == [col.name] and len(t.primary_key) == 1):
                continue
            target, confidence = None, 0.0
            # 1) same name as another table's distinctive PK
            hits = [h for h in pk_names.get(_norm(col.name), []) if h[1] is not t]
            if len(hits) == 1:
                target, confidence = hits[0], 0.9
            # 2) <entity>_id -> table named entity / entities
            elif (m := ID_SUFFIX.match(col.name)) and _norm(m.group("base")) not in {"", "parent"}:
                raw = m.group("base")
                last = re.split(r"[_\s]|(?<=[a-z])(?=[A-Z])", raw)[-1].lower()
                # full prefix first (customer_id), then last token (hod_emp_id -> emp), then its expansion
                for base, conf in ((_norm(raw), 0.75), (last, 0.6), (_norm(ABBREVIATIONS.get(last, "")), 0.6)):
                    if not base:
                        continue
                    cands = [h for h in by_name.get(base, []) + by_name.get(_norm(singular(base)), [])
                             if h[1] is not t and len(h[1].primary_key) == 1]
                    cands = list({id(h[1]): h for h in cands}.values())
                    same_ns = [h for h in cands if h[0] is ns]
                    if len(cands) == 1 or len(same_ns) == 1:
                        target, confidence = (same_ns or cands)[0], conf
                        break
            if target:
                tns, tt = target
                t.foreign_keys.append(ForeignKey(
                    columns=[col.name], referred_schema=tns.name, referred_table=tt.name,
                    referred_columns=list(tt.primary_key), inferred=True, confidence=confidence))
                added += 1
    return added


def infer_relationships(schema: DatabaseSchema) -> dict[str, int]:
    pks = infer_primary_keys(schema)
    fks = infer_foreign_keys(schema)
    return {"primary_keys_inferred": pks, "foreign_keys_inferred": fks}


def relationship_map(schema: DatabaseSchema) -> dict[int, set[int]]:
    """Undirected adjacency between tables (by id()) — used for layout and LLM context."""
    adj: dict[int, set[int]] = {id(t): set() for _, t in schema.all_tables()}
    for ns, t in schema.all_tables():
        for fk in t.foreign_keys:
            hit = schema.find_table(fk.referred_table, fk.referred_schema or ns.name, ns.source)
            if hit and hit[1] is not t:
                adj[id(t)].add(id(hit[1]))
                adj[id(hit[1])].add(id(t))
        for rel in t.relationships:
            hit = schema.find_table(rel.target_table, rel.target_schema or ns.name, ns.source)
            if hit and hit[1] is not t:
                adj[id(t)].add(id(hit[1]))
                adj[id(hit[1])].add(id(t))
    return adj


def related_table_names(schema: DatabaseSchema, table: Table) -> list[str]:
    """Tables linked to `table` by FK (either direction) or association, within its own source."""
    home = next((ns for ns, t in schema.all_tables() if t is table), None)
    names = {fk.referred_table for fk in table.foreign_keys} | {r.target_table for r in table.relationships}
    for ns, other in schema.all_tables():
        if home is not None and ns.source != home.source:
            continue
        if any(fk.referred_table.lower() == table.name.lower() for fk in other.foreign_keys):
            names.add(other.name)
    names.discard(table.name)
    return sorted(names)
