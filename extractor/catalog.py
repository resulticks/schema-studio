"""Multi-source catalogs: apply user annotations to extracted schemas and merge them into one schema.

The merged result is an ordinary DatabaseSchema, so every writer (and Schema DocGen) reads it as-is:
- one source:  namespaces keep their names;
- several:     namespaces are named "<source>.<schema>" so identical schema/table names from different
               databases never collide. Each namespace keeps `source` and the original `schema_name`.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone

from .models import (
    Annotation, Column, DatabaseSchema, Namespace, SourceInfo, SourceType, Table, View, annotation_key,
)

ObjectKind = str  # table | view | column


@dataclass
class ObjectRef:
    key: str
    kind: ObjectKind
    source: str
    namespace: str | None
    table: str
    column: str | None
    obj: Table | View | Column
    parent: Table | View | None = None


def iter_objects(schema: DatabaseSchema, source: str) -> Iterator[ObjectRef]:
    """Every table, view and column of one source's schema, with its annotation key."""
    for ns in schema.namespaces:
        for t in ns.tables:
            yield ObjectRef(annotation_key(source, ns.name, t.name), "table", source, ns.name, t.name, None, t)
            for c in t.columns:
                yield ObjectRef(annotation_key(source, ns.name, t.name, c.name), "column", source, ns.name,
                                t.name, c.name, c, t)
        for v in ns.views:
            yield ObjectRef(annotation_key(source, ns.name, v.name), "view", source, ns.name, v.name, None, v)
            for c in v.columns:
                yield ObjectRef(annotation_key(source, ns.name, v.name, c.name), "column", source, ns.name,
                                v.name, c.name, c, v)


def _apply_doc(obj: Table | View | Column, ann: Annotation) -> None:
    if ann.description:
        obj.description = ann.description.strip()
    if ann.business_name:
        obj.business_name = ann.business_name.strip()
    if ann.classification:
        obj.classification = ann.classification.strip()
    if ann.tags:
        obj.tags = [t.strip() for t in ann.tags if t.strip()]


def apply_annotations(schema: DatabaseSchema, source: str, annotations: dict[str, Annotation]) -> DatabaseSchema:
    """Return a copy with descriptions/edits applied and excluded tables, views and columns removed."""
    out = schema.model_copy(deep=True)
    if not annotations:
        return out
    get = annotations.get
    for ns in out.namespaces:
        kept_tables = []
        for t in ns.tables:
            t_ann = get(annotation_key(source, ns.name, t.name))
            if t_ann and not t_ann.include:
                continue
            if t_ann:
                _apply_doc(t, t_ann)
            pk = list(t.primary_key)
            kept_cols = []
            for c in t.columns:
                c_ann = get(annotation_key(source, ns.name, t.name, c.name))
                if c_ann and not c_ann.include:
                    pk = [p for p in pk if p != c.name]
                    continue
                if c_ann:
                    _apply_doc(c, c_ann)
                    if c_ann.data_type:
                        c.extras["extracted_data_type"] = c.data_type
                        c.data_type = c_ann.data_type.strip()
                    if c_ann.nullable is not None:
                        c.nullable = c_ann.nullable
                    if c_ann.primary_key is True and c.name not in pk:
                        pk.append(c.name)
                    elif c_ann.primary_key is False:
                        pk = [p for p in pk if p != c.name]
                kept_cols.append(c)
            for i, c in enumerate(kept_cols, 1):
                c.ordinal = i
            if pk != t.primary_key:
                order = {c.name: i for i, c in enumerate(kept_cols)}
                t.primary_key = sorted(pk, key=lambda n: order.get(n, 10**6))
                for c in kept_cols:
                    if c.name in t.primary_key:
                        c.nullable = False
            names = {c.name for c in kept_cols}
            t.columns = kept_cols
            t.foreign_keys = [fk for fk in t.foreign_keys if set(fk.columns) <= names]
            t.indexes = [ix for ix in t.indexes if all(c in names or "(" in c or " " in c for c in ix.columns)]
            t.unique_constraints = [u for u in t.unique_constraints if set(u.columns) <= names]
            kept_tables.append(t)
        ns.tables = kept_tables
        kept_views = []
        for v in ns.views:
            v_ann = get(annotation_key(source, ns.name, v.name))
            if v_ann and not v_ann.include:
                continue
            if v_ann:
                _apply_doc(v, v_ann)
            cols = []
            for c in v.columns:
                c_ann = get(annotation_key(source, ns.name, v.name, c.name))
                if c_ann and not c_ann.include:
                    continue
                if c_ann:
                    _apply_doc(c, c_ann)
                    if c_ann.data_type:
                        c.data_type = c_ann.data_type.strip()
                    if c_ann.nullable is not None:
                        c.nullable = c_ann.nullable
                cols.append(c)
            v.columns = cols
            kept_views.append(v)
        ns.views = kept_views

    # drop FKs that now point at excluded tables
    remaining = {(ns.name, t.name) for ns in out.namespaces for t in ns.tables}
    for ns in out.namespaces:
        for t in ns.tables:
            t.foreign_keys = [fk for fk in t.foreign_keys
                              if (fk.referred_schema or ns.name, fk.referred_table) in remaining]
            t.relationships = [r for r in t.relationships if (r.target_schema or ns.name, r.target_table) in remaining]
    return out


def merge(name: str, parts: list[tuple[str, DatabaseSchema | None, str | None]],
          annotations: dict[str, Annotation] | None = None) -> DatabaseSchema:
    """parts: (source name, extracted schema or None, error). Returns one documented schema."""
    annotations = annotations or {}
    multi = len(parts) > 1
    infos: list[SourceInfo] = []
    namespaces: list[Namespace] = []
    warnings: list[str] = []
    types: set[SourceType] = set()
    for source, schema, error in parts:
        if schema is None:
            warnings.append(f"[{source}] not extracted: {error or 'unknown error'}")
            continue
        types.add(schema.source_type)
        infos.append(SourceInfo(name=source, source_type=schema.source_type, database=schema.database,
                                server_version=schema.server_version, default_namespace=schema.default_namespace,
                                extracted_at=schema.extracted_at, error=error))
        documented = apply_annotations(schema, source, annotations)
        warnings += [f"[{source}] {w}" if multi else w for w in documented.warnings]
        for ns in documented.namespaces:
            original = ns.schema_name or ns.name
            qualified = (f"{source}.{original}" if original else source) if multi else ns.name
            for t in ns.tables:
                for fk in t.foreign_keys:
                    if multi:
                        target = fk.referred_schema or original
                        fk.referred_schema = f"{source}.{target}" if target else source
                for rel in t.relationships:
                    if multi:
                        target = rel.target_schema or original
                        rel.target_schema = f"{source}.{target}" if target else source
            namespaces.append(ns.model_copy(update={"name": qualified, "source": source, "schema_name": original}))
    single = infos[0] if len(infos) == 1 else None
    return DatabaseSchema(
        source_type=next(iter(types)) if len(types) == 1 else None,
        database=single.database if single and not multi else name,
        server_version=single.server_version if single and not multi else None,
        default_namespace=single.default_namespace if single and not multi else None,
        extracted_at=datetime.now(timezone.utc),
        namespaces=namespaces,
        sources=infos,
        warnings=warnings,
    )


def coverage(schema: DatabaseSchema) -> dict[str, int]:
    """How much of a (merged) schema is described."""
    objs = [t for ns in schema.namespaces for t in (*ns.tables, *ns.views)]
    cols = [c for o in objs for c in o.columns]
    return {
        "objects": len(objs),
        "objects_described": sum(1 for o in objs if o.description or o.comment),
        "columns": len(cols),
        "columns_described": sum(1 for c in cols if c.description or c.comment),
    }
