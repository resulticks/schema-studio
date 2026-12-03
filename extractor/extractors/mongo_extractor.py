"""MongoDB extractor: infers a schema by sampling documents.

Each database becomes a namespace and each collection a table. Nested fields
are flattened to dotted paths (``address.city``), array elements use ``[]``
(``items[].sku``). Every column records how often it appeared and which BSON
types were seen, so a mixed or sparse field is visible instead of hidden.
"""
from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus, urlencode

from ..config import get_settings
from ..models import (
    Column, DatabaseSchema, DiscoveredNamespace, DiscoveredObject, DiscoveryResult, Index, Namespace, SourceType,
    Table, View,
)
from .base import BaseExtractor, DriverNotInstalledError, ExtractionError

log = logging.getLogger(__name__)

try:
    from bson import Binary, Decimal128, Int64, ObjectId, Timestamp, json_util
except ImportError:  # pragma: no cover - pymongo not installed
    Binary = Decimal128 = Int64 = ObjectId = Timestamp = json_util = None  # type: ignore

GENERIC_TYPES = {
    "int": "INTEGER", "long": "BIGINT", "double": "FLOAT", "decimal": "NUMERIC",
    "string": "STRING", "bool": "BOOLEAN", "date": "DATETIME", "objectId": "STRING",
    "binData": "BINARY", "object": "JSON", "array": "ARRAY", "timestamp": "DATETIME",
}


def bson_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if Int64 is not None and isinstance(value, Int64):
        return "long"
    if isinstance(value, int):
        return "int" if -(2**31) <= value < 2**31 else "long"
    if isinstance(value, float):
        return "double"
    if isinstance(value, str):
        return "string"
    if isinstance(value, datetime):
        return "date"
    if ObjectId is not None and isinstance(value, ObjectId):
        return "objectId"
    if Decimal128 is not None and isinstance(value, Decimal128):
        return "decimal"
    if isinstance(value, (bytes, bytearray)) or (Binary is not None and isinstance(value, Binary)):
        return "binData"
    if Timestamp is not None and isinstance(value, Timestamp):
        return "timestamp"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, (list, tuple)):
        return "array"
    return type(value).__name__


class MongoExtractor(BaseExtractor):
    system_namespaces = {"admin", "local", "config"}

    def __init__(self, connection, options):
        super().__init__(connection, options)
        self.settings = get_settings()

    def _client(self):
        try:
            from pymongo import MongoClient
        except ImportError as exc:
            raise DriverNotInstalledError("mongodb", "pymongo") from exc
        c = self.connection
        if c.url is not None:
            uri = c.url.get_secret_value()
        else:
            auth = ""
            if c.username:
                pw = c.resolve_password()
                auth = quote_plus(c.username) + (f":{quote_plus(pw)}" if pw else "") + "@"
            uri = f"mongodb://{auth}{c.host}:{c.port or 27017}/"
            if c.options:
                uri += "?" + urlencode(c.options)
        return MongoClient(uri, serverSelectionTimeoutMS=self.settings.mongo_timeout_ms)

    def discover(self) -> DiscoveryResult:
        from pymongo.errors import ConfigurationError, PyMongoError

        client = self._client()
        try:
            try:
                info = client.server_info()
            except PyMongoError as exc:
                raise ExtractionError(f"Could not connect to mongodb: {exc.__class__.__name__}: "
                                      f"{str(exc).splitlines()[0][:300]}") from exc
            database = self.connection.database
            if not database and self.connection.url is not None:
                try:
                    database = client.get_default_database().name
                except ConfigurationError:
                    database = None
            names = [database] if database else sorted(client.list_database_names())
            out = []
            for name in names:
                if name != database and not self.options.include_system_schemas \
                        and name.lower() in self.system_namespaces:
                    continue
                objs = []
                for c in sorted(client[name].list_collections(), key=lambda i: i["name"]):
                    if c["name"].startswith("system."):
                        continue
                    objs.append(DiscoveredObject(name=c["name"],
                                                 kind="view" if c.get("type") == "view" else "collection"))
                out.append(DiscoveredNamespace(name=name, objects=objs))
            return DiscoveryResult(source_type=SourceType.MONGODB, database=database,
                                   server_version=info.get("version"), namespaces=out)
        finally:
            client.close()

    def extract(self) -> DatabaseSchema:
        from pymongo.errors import ConfigurationError, PyMongoError

        client = self._client()
        try:
            try:
                info = client.server_info()
            except PyMongoError as exc:
                raise ExtractionError(f"Could not connect to mongodb: {exc.__class__.__name__}: "
                                      f"{str(exc).splitlines()[0][:300]}") from exc

            database = self.connection.database
            if not database and self.connection.url is not None:
                try:
                    database = client.get_default_database().name
                except ConfigurationError:
                    database = None

            db_names = [database] if database else sorted(client.list_database_names())
            namespaces = [self._extract_db(client[name]) for name in db_names
                          if name == database or self.namespace_allowed(name)]
            return DatabaseSchema(
                source_type=SourceType.MONGODB,
                database=database,
                server_version=info.get("version"),
                default_namespace=database,
                namespaces=namespaces,
                warnings=self.warnings,
            )
        finally:
            client.close()

    def _extract_db(self, db) -> Namespace:
        log.info("Sampling database %s", db.name)
        tables: list[Table] = []
        views: list[View] = []
        for info in sorted(db.list_collections(), key=lambda i: i["name"]):
            name, ctype = info["name"], info.get("type", "collection")
            if name.startswith("system.") or not self.table_allowed(name, db.name):
                continue
            coll = db[name]
            opts = info.get("options") or {}
            if ctype == "view":
                if self.options.include_views:
                    definition = None
                    if self.options.include_view_definitions:
                        definition = json_util.dumps({"viewOn": opts.get("viewOn"), "pipeline": opts.get("pipeline")})
                    views.append(View(name=name, definition=definition, columns=self._infer(coll)))
                continue

            extras: dict[str, Any] = {"collection_type": ctype}
            if opts.get("validator"):
                extras["validator"] = json.loads(json_util.dumps(opts["validator"]))
            if opts.get("timeseries"):
                extras["timeseries"] = json.loads(json_util.dumps(opts["timeseries"]))
            try:
                extras["estimated_document_count"] = coll.estimated_document_count()
            except Exception:  # noqa: BLE001
                pass

            tables.append(Table(
                name=name,
                columns=self._infer(coll),
                primary_key=["_id"],
                indexes=self._indexes(coll),
                extras=extras,
            ))
        return Namespace(name=db.name, tables=tables, views=views)

    def _indexes(self, coll) -> list[Index]:
        out = []
        try:
            for name, spec in coll.index_information().items():
                keys = spec.get("key", [])
                extras = {"key": [[k, str(d)] for k, d in keys]}
                for opt in ("sparse", "expireAfterSeconds", "partialFilterExpression"):
                    if opt in spec:
                        extras[opt] = json.loads(json_util.dumps(spec[opt]))
                out.append(Index(name=name, columns=[k for k, _ in keys],
                                 unique=bool(spec.get("unique")) or name == "_id_", extras=extras))
        except Exception as exc:  # noqa: BLE001
            self.warn(f"Could not read indexes of {coll.full_name}: {exc}")
        return out

    def _infer(self, coll) -> list[Column]:
        size = self.options.sample_size or self.settings.mongo_sample_size
        try:
            docs = list(coll.aggregate([{"$sample": {"size": size}}], allowDiskUse=True))
        except Exception as exc:  # noqa: BLE001
            self.warn(f"$sample failed on {coll.full_name} ({exc}); using first {size} documents")
            docs = list(coll.find().limit(size))

        types: dict[str, Counter] = defaultdict(Counter)
        presence: Counter = Counter()
        order: dict[str, None] = {}
        for doc in docs:
            seen: set[str] = set()
            self._walk(doc, "", types, seen, order, 0)
            presence.update(seen)

        total = len(docs)
        columns = []
        for i, path in enumerate(order, 1):
            counts = types[path]
            non_null = sorted(t for t in counts if t != "null")
            data_type = "|".join(non_null) if non_null else "null"
            columns.append(Column(
                name=path,
                ordinal=i,
                data_type=data_type,
                generic_type=GENERIC_TYPES.get(non_null[0]) if len(non_null) == 1 else ("MIXED" if non_null else None),
                nullable=path != "_id" and (presence[path] < total or "null" in counts),
                extras={
                    "presence_ratio": round(presence[path] / total, 4) if total else 0.0,
                    "type_counts": dict(counts),
                    "sampled_documents": total,
                },
            ))
        return columns

    def _walk(self, doc: dict, prefix: str, types, seen, order, depth: int) -> None:
        for key, value in doc.items():
            self._record(f"{prefix}.{key}" if prefix else str(key), value, types, seen, order, depth)

    def _record(self, path: str, value: Any, types, seen, order, depth: int) -> None:
        order.setdefault(path, None)
        seen.add(path)
        types[path][bson_type_name(value)] += 1
        if depth >= self.settings.mongo_max_depth:
            return
        if isinstance(value, dict):
            self._walk(value, path, types, seen, order, depth + 1)
        elif isinstance(value, (list, tuple)):
            for item in value[: self.settings.mongo_array_sample]:
                self._record(f"{path}[]", item, types, seen, order, depth + 1)
