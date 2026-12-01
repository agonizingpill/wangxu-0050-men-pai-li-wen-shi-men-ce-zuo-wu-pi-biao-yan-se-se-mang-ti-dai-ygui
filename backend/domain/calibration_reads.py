"""Calibration reads, grouped by physical calibration coupon.

同一张校准试片（coupon）可以读出多条样本；新增读样时必须带试片号。旧样在
补齐试片号之前不参与新版读样的留一验收，也不能进新版。
"""
from pydantic import Field

from domain.designs import FEATURES, Measurements

COUPON_PATTERN = r"^[A-Z0-9-]{3,30}$"


class Reference(Measurements):
    serial: str = Field(pattern=r"^[A-Z0-9-]{3,30}$")
    recognized: bool
    coupon: str = Field(pattern=COUPON_PATTERN)


class CouponBackfill(Measurements):
    coupon: str = Field(pattern=COUPON_PATTERN)


def _invalidate_acceptances(conn):
    """源数据更新就把旧验收作废，发布新版必须重算。"""
    conn.execute("UPDATE recognition_acceptances SET stale=true WHERE stale=false")


def add(conn, sample):
    _invalidate_acceptances(conn)
    return conn.execute(
        "INSERT INTO calibration_reads(serial,texture,contrast,shape_separation,ink_saturation,recognized,coupon) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (sample.serial, sample.texture, sample.contrast, sample.shape_separation,
         sample.ink_saturation, sample.recognized, sample.coupon),
    ).fetchone()


def backfill_coupon(conn, serial, coupon):
    """给旧样补齐试片号；补齐后该样才能进入新版读样。"""
    row = conn.execute("SELECT * FROM calibration_reads WHERE serial=%s", (serial,)).fetchone()
    if row is None:
        from core.errors import DomainError
        raise DomainError(404, "Calibration read not found")
    _invalidate_acceptances(conn)
    return conn.execute(
        "UPDATE calibration_reads SET coupon=%s WHERE serial=%s RETURNING *", (coupon, serial),
    ).fetchone()


def load(conn):
    return conn.execute("SELECT * FROM calibration_reads ORDER BY serial").fetchall()


def load_coupon_reads(conn):
    """只返回已带试片号的读样，供留一验收和新版发布使用。"""
    return conn.execute(
        "SELECT * FROM calibration_reads WHERE coupon IS NOT NULL ORDER BY serial"
    ).fetchall()


def features(item):
    return [item[name] for name in FEATURES]
