"""In-memory stand-in for a psycopg connection covering the SQL used by the domain.

本机没有 PostgreSQL 服务端，测试用这个最小假连接验证领域流程与 SQL 形状；
迁移本身的 SQL 结构另由文件断言守护。
"""
import copy
import re
from contextlib import contextmanager

from psycopg.types.json import Jsonb

SCHEMA = {
    "bays": {"pk": "code", "columns": ["code", "greenhouse", "mounting_slot"]},
    "crops": {"pk": "batch", "columns": ["batch", "bay", "crop_name", "registered_on"]},
    "marker_prints": {
        "pk": "code",
        "columns": ["code", "batch", "symbol", "texture", "contrast", "shape_separation",
                    "ink_saturation", "state", "created_by"],
        "defaults": {"state": "draft"},
    },
    "bay_mounts": {"pk": "bay", "columns": ["bay", "marker", "physical_code"]},
    "calibration_reads": {
        "pk": "serial",
        "columns": ["serial", "texture", "contrast", "shape_separation", "ink_saturation",
                    "recognized", "coupon"],
    },
    "recognition_acceptances": {
        "pk": "id", "identity": ["id"],
        "columns": ["id", "corpus_sha256", "sample_count", "coupon_count", "folds",
                    "recognized_recall", "unrecognized_recall", "passed", "stale", "created_at"],
        "defaults": {"stale": False, "created_at": "2026-12-01T00:00:00Z"},
    },
    "recognition_versions": {
        "pk": "id", "identity": ["id"],
        "columns": ["id", "version", "kind", "corpus_sha256", "sample_count", "coupon_count",
                    "weights", "span", "smallest", "reads", "acceptance", "accepted",
                    "published", "created_at"],
        "defaults": {"published": False, "created_at": "2026-12-01T00:00:00Z"},
    },
    "marker_screenings": {
        "pk": "id", "identity": ["id"],
        "columns": ["id", "marker", "result", "recognition_version"],
    },
    "jobs": {
        "pk": "id", "identity": ["id"],
        "columns": ["id", "kind", "payload", "status", "result", "error", "created_at", "completed_at"],
        "defaults": {"status": "queued", "created_at": "2026-12-01T00:00:00Z"},
    },
}


def _normalize(sql):
    return re.sub(r"\s+", " ", sql).strip().rstrip(";")


def _unwrap(value):
    return value.obj if isinstance(value, Jsonb) else value


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def executemany(self, sql, seq):
        for params in seq:
            self.conn.execute(sql, params)


class FakeConn:
    def __init__(self):
        self.tables = {name: [] for name in SCHEMA}
        self._snapshots = []

    def transaction(self):
        @contextmanager
        def begin():
            self._snapshots.append(copy.deepcopy(self.tables))
            try:
                yield self
            except Exception:
                self.tables = self._snapshots.pop()
                raise
            self._snapshots.pop()

        return begin()

    def cursor(self):
        return FakeCursor(self)

    # -- SQL handling -------------------------------------------------------
    def execute(self, sql, params=None):
        statement = _normalize(sql).replace(" FOR UPDATE", "")
        params = [_unwrap(p) for p in (params or [])]
        if statement.startswith("INSERT"):
            return self._insert(statement, params)
        if statement.startswith("UPDATE"):
            return self._update(statement, params)
        return self._select(statement, params)

    def _next_id(self, table):
        return max((row["id"] for row in self.tables[table]), default=0) + 1

    def _insert(self, statement, params):
        match = re.match(r"INSERT INTO (\w+)\s*(?:\(([^)]+)\))?\s*VALUES\s*\(([^)]+)\)(.*)", statement)
        table, raw_columns, values_sql, tail = match.groups()
        spec = SCHEMA[table]
        given_columns = [c.strip() for c in raw_columns.split(",")] if raw_columns else spec["columns"]
        placeholders = list(params)
        row = dict(spec.get("defaults", {}))
        for column, token in zip(given_columns, [t.strip() for t in values_sql.split(",")], strict=True):
            if token == "%s":
                row[column] = placeholders.pop(0)
            elif token in ("true", "false"):
                row[column] = token == "true"
            else:
                row[column] = token
        if "id" in spec.get("identity", []) and "id" not in given_columns:
            row["id"] = self._next_id(table)
        pk = spec["pk"]
        conflict = any(r[pk] == row[pk] for r in self.tables[table])
        if conflict and "ON CONFLICT DO NOTHING" in tail:
            return FakeResult([])
        if conflict:
            raise RuntimeError(f"duplicate primary key on {table}")
        self.tables[table].append(row)
        return FakeResult([copy.deepcopy(row)] if "RETURNING *" in tail else [])

    def _update(self, statement, params):
        match = re.match(
            r"UPDATE (\w+) SET (.+?)(?: WHERE (.+?))?( RETURNING \*)?$", statement,
        )
        table, assignments, where, returning = match.groups()
        placeholders = list(params)
        assigned = {}
        for piece in assignments.split(","):
            column, value = piece.strip().split("=", 1)
            column = column.strip()
            value = value.strip()
            if value == "%s":
                assigned[column] = placeholders.pop(0)
            elif value in ("true", "false"):
                assigned[column] = value == "true"
            else:
                assigned[column] = value
        target = self._filter(table, where, placeholders)
        changed = []
        for row in self.tables[table]:
            if row in target:
                row.update(assigned)
                changed.append(copy.deepcopy(row))
        return FakeResult(changed if returning else [])

    def _select(self, statement, params):
        match = re.match(
            r"SELECT (.+?) FROM (\w+)(?: WHERE (.+?))?(?: ORDER BY (.+?))?(?: LIMIT (\d+))?$",
            statement,
        )
        columns, table, where, order, limit = match.groups()
        rows = self._filter(table, where, list(params))
        if order:
            field = order.split()[0]
            descending = "DESC" in order.upper()
            rows = sorted(rows, key=lambda r: r[field], reverse=descending)
        if limit:
            rows = rows[: int(limit)]
        if columns == "1":
            return FakeResult([{"?column?": 1}] if rows else [])
        if columns.startswith("count(*)"):
            alias = columns.split("AS")[1].strip() if "AS" in columns else "count"
            return FakeResult([{alias: len(rows)}])
        if columns == "*":
            return FakeResult(copy.deepcopy(rows))
        names = [c.strip() for c in columns.split(",")]
        return FakeResult([{name: row[name] for name in names} for row in rows])

    def _filter(self, table, where, params):
        rows = self.tables[table]
        if not where:
            return list(rows)
        values = list(params)
        for predicate in [p.strip() for p in where.split(" AND ")]:
            if predicate.endswith("IS NOT NULL"):
                column = predicate.split()[0]
                rows = [r for r in rows if r.get(column) is not None]
            elif "=" in predicate:
                column, value = predicate.split("=", 1)
                column = column.strip()
                value = value.strip()
                if value == "%s":
                    wanted = values.pop(0)
                    rows = [r for r in rows if r[column] == wanted]
                elif value in ("true", "false"):
                    rows = [r for r in rows if r[column] is (value == "true")]
            else:  # bare boolean column, e.g. WHERE published
                rows = [r for r in rows if r[predicate] is True]
        return list(rows)
