"""Freeze the weighted feature screen for a particular marker print.

筛牌任务在接单时钉住当时已发布的整版读样；worker 执行时按钉版快照计算，
排队期间即使有新版发布也不换版。
"""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import designs, recognition


def run(conn, code, version_id):
    marker = designs.draft(conn, code)
    result = recognition.screen_marker(conn, marker, version_id)
    return conn.execute(
        "INSERT INTO marker_screenings(marker,result,recognition_version) VALUES (%s,%s,%s) RETURNING *",
        (code, Jsonb(result), version_id),
    ).fetchone()


def get(conn, ident):
    row = conn.execute("SELECT * FROM marker_screenings WHERE id=%s", (ident,)).fetchone()
    if row is None:
        raise DomainError(404, "Marker screening not found")
    return row
