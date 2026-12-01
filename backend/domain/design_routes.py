"""Register actual print versions and request one feature assessment."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain import assessments, calibration_reads, designs, recognition

router = APIRouter(tags=["Marker measurement"])


@router.post("/crops/{batch}/markers", status_code=201)
def print_marker(batch: str, body: designs.Print, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return designs.issue(conn, batch, body, actor["username"])


@router.get("/markers/{code}")
def marker(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return designs.row(conn, code)


@router.post("/markers/{code}/screening", status_code=202)
def screen(code: str, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        designs.draft(conn, code)
        # 接单时刻钉住当时已发布的整版读样；排队跨过发布也不换版。
        version_id = recognition.pin_for_screening(conn)
        return enqueue(conn, "marker_screen", {"marker": code, "recognition_version_id": version_id})


@router.get("/screenings/{ident}")
def assessment(ident: int, _actor=Depends(allow())):
    with transaction() as conn:
        return assessments.get(conn, ident)


@router.post("/calibration-reads", status_code=201)
def reference(body: calibration_reads.Reference, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return calibration_reads.add(conn, body)
