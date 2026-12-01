"""Durable ReliefF marker screening against a pinned recognition version."""
from core.errors import DomainError
from domain.assessments import run as assess


def run(conn, kind, payload):
    if kind == "marker_screen":
        # 版本 id 在接单（入队）时已钉死，worker 只按钉版计算。
        return assess(conn, payload["marker"], payload["recognition_version_id"])
    raise DomainError(422, "Unknown greenhouse plaque task")
