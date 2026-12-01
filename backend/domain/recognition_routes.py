"""Recognition corpus acceptance, version release and coupon backfill."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import calibration_reads, recognition

router = APIRouter(tags=["Recognition versions"])


@router.post("/recognition/acceptance", status_code=201)
def accept(_actor=Depends(allow("admin"))):
    """逐张留出试片验收：用其余试片学权重，判完留出试片的每一条读样。"""
    with transaction() as conn:
        return recognition.evaluate_acceptance(conn)


@router.get("/recognition/acceptance/latest")
def latest_acceptance(_actor=Depends(allow())):
    with transaction() as conn:
        return recognition.latest_acceptance(conn)


@router.post("/recognition/versions/baseline", status_code=201)
def baseline(_actor=Depends(allow("admin"))):
    """把现用读样冻结为初版（旧样无需试片号即可先有可用版本）。"""
    with transaction() as conn:
        return recognition.publish_baseline(conn)


@router.post("/recognition/versions", status_code=201)
def release(_actor=Depends(allow("admin"))):
    """旧样补齐试片号并通过留一验收后，发布新版整版读样。"""
    with transaction() as conn:
        return recognition.publish_validated(conn)


@router.get("/recognition/versions")
def versions(_actor=Depends(allow())):
    with transaction() as conn:
        return recognition.list_versions(conn)


@router.get("/recognition/versions/current")
def current_version(_actor=Depends(allow())):
    with transaction() as conn:
        return recognition.current_published(conn)


@router.post("/calibration-reads/{serial}/coupon", status_code=200)
def backfill(serial: str, body: calibration_reads.CouponBackfill, _actor=Depends(allow("admin"))):
    """给旧样补齐试片号；补齐后该样才能进入新版读样。"""
    with transaction() as conn:
        return calibration_reads.backfill_coupon(conn, serial, body.coupon)
