"""Route wiring: screening enqueue pins the published version; responses expose it."""
import core.db as db
from domain import calibration_reads, design_routes, recognition_routes
from tests.fakedb import FakeConn
from tests.test_recognition_flow import insert_corpus, seed_bay_and_crop


class FakeTransaction:
    def __init__(self, conn):
        self.conn = conn

    def __call__(self):
        outer = self

        class Ctx:
            def __enter__(self_inner):
                return outer.conn

            def __exit__(self_inner, *_exc):
                return False

        return Ctx()


def make_app_conn(monkeypatch):
    conn = FakeConn()
    fake_transaction = FakeTransaction(conn)
    # 路由模块以 `from core.db import transaction` 绑定，需逐模块替换。
    monkeypatch.setattr(db, "transaction", fake_transaction)
    monkeypatch.setattr(design_routes, "transaction", fake_transaction)
    monkeypatch.setattr(recognition_routes, "transaction", fake_transaction)

    def fake_enqueue(_conn, kind, payload):
        job = {
            "id": conn._next_id("jobs"), "kind": kind, "payload": payload,
            "status": "queued", "result": None, "error": None,
            "created_at": "2026-12-01T00:00:00Z", "completed_at": None,
        }
        conn.tables["jobs"].append(job)
        return {"id": job["id"], "kind": kind, "status": "queued", "payload": payload}

    monkeypatch.setattr(design_routes, "enqueue", fake_enqueue)
    return conn


ADMIN = {"id": 1, "username": "admin", "role": "admin"}
OPERATOR = {"id": 2, "username": "operator", "role": "operator"}


def test_routes_are_registered():
    paths = {route.path for route in recognition_routes.router.routes}
    assert "/recognition/acceptance" in paths
    assert "/recognition/acceptance/latest" in paths
    assert "/recognition/versions" in paths
    assert "/recognition/versions/baseline" in paths
    assert "/recognition/versions/current" in paths
    assert "/calibration-reads/{serial}/coupon" in paths


def test_screening_route_pins_published_version(monkeypatch):
    conn = make_app_conn(monkeypatch)
    seed_bay_and_crop(conn)
    insert_corpus(conn)
    baseline = recognition_routes.baseline(ADMIN)
    assert baseline["published"] is True

    from domain import designs
    designs.issue(
        conn, "LOT-MINT",
        designs.Print(
            code="MARK-TRI", symbol="triangle", texture=.3, contrast=.95,
            shape_separation=.94, ink_saturation=.7,
        ),
        "operator",
    )

    job = design_routes.screen("MARK-TRI", OPERATOR)
    assert job["status"] == "queued"
    assert job["kind"] == "marker_screen"
    assert job["payload"]["recognition_version_id"] == baseline["id"]

    current = recognition_routes.current_version(ADMIN)
    assert current["id"] == baseline["id"]
    versions = recognition_routes.versions(ADMIN)
    assert versions[0]["version"] == "READ-V001"


def test_acceptance_route_roundtrip(monkeypatch):
    conn = make_app_conn(monkeypatch)
    insert_corpus(conn)
    acceptance = recognition_routes.accept(ADMIN)
    assert acceptance["passed"] is True
    assert acceptance["stale"] is False
    latest = recognition_routes.latest_acceptance(ADMIN)
    assert latest["id"] == acceptance["id"]
    assert latest["fresh"] is True

    # 新增读样后，路由视角同样看到验收作废。
    from domain import calibration_reads
    extra = dict(conn.tables["calibration_reads"][0], serial="READ-EXTRA", coupon="COUPON-77")
    calibration_reads.add(conn, calibration_reads.Reference(**extra))
    assert recognition_routes.latest_acceptance(ADMIN)["fresh"] is False


def test_backfill_route(monkeypatch):
    conn = make_app_conn(monkeypatch)
    insert_corpus(conn)
    conn.tables["calibration_reads"].append({
        "serial": "READ-LEGACY", "texture": .2, "contrast": .3, "shape_separation": .4,
        "ink_saturation": .5, "recognized": False, "coupon": None,
    })
    body = calibration_reads.CouponBackfill(
        texture=.2, contrast=.3, shape_separation=.4, ink_saturation=.5, coupon="COUPON-09",
    )
    row = recognition_routes.backfill("READ-LEGACY", body, ADMIN)
    assert row["coupon"] == "COUPON-09"
