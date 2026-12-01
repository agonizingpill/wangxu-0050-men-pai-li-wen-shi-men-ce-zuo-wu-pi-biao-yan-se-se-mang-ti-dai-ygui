"""End-to-end domain flow on the in-memory fake connection."""
import pytest

from core.errors import DomainError
from domain import (
    assessments,
    calibration_reads,
    designs,
    recognition,
    relieff,
    tasks,
)
from tests.fakedb import FakeConn
from tests.test_relieff_loco import make_records


@pytest.fixture()
def conn():
    return FakeConn()


def seed_bay_and_crop(conn):
    conn.tables["bays"].append({"code": "BAY-A01", "greenhouse": "Pine-east", "mounting_slot": "03"})
    conn.tables["crops"].append(
        {"batch": "LOT-MINT", "bay": "BAY-A01", "crop_name": "Mint", "registered_on": "2026-12-01"},
    )


def insert_corpus(conn, *, noise=0.0):
    for row in make_records(noise=noise):
        calibration_reads.add(conn, calibration_reads.Reference(
            serial=row["serial"], texture=row["texture"], contrast=row["contrast"],
            shape_separation=row["shape_separation"], ink_saturation=row["ink_saturation"],
            recognized=row["recognized"], coupon=row["coupon"],
        ))


def test_baseline_then_validated_release_flow(conn):
    seed_bay_and_crop(conn)
    insert_corpus(conn)

    baseline = recognition.publish_baseline(conn)
    assert baseline["kind"] == "legacy_baseline"
    assert baseline["version"] == "READ-V001"
    assert baseline["published"] is True
    assert baseline["sample_count"] == 72
    assert baseline["coupon_count"] == 8
    assert baseline["acceptance"] is None

    acceptance = recognition.evaluate_acceptance(conn)
    assert acceptance["passed"] is True
    assert acceptance["stale"] is False
    assert len(acceptance["folds"]) == 8

    validated = recognition.publish_validated(conn)
    assert validated["kind"] == "validated"
    assert validated["version"] == "READ-V002"
    assert validated["acceptance"] == acceptance["id"]

    versions = recognition.list_versions(conn)
    assert [v["version"] for v in versions] == ["READ-V001", "READ-V002"]
    # 同一时刻只有一版处于发布态，发布是整版切换。
    published = [v for v in versions if v["published"]]
    assert len(published) == 1 and published[0]["version"] == "READ-V002"
    assert recognition.current_published(conn)["id"] == validated["id"]


def test_source_change_invalidates_acceptance_and_blocks_release(conn):
    insert_corpus(conn)
    acceptance = recognition.evaluate_acceptance(conn)
    assert acceptance["stale"] is False

    # 源数据更新：新增一条读样，旧验收立即作废。
    extra = make_records()[0]
    extra = dict(extra, serial="READ-900", coupon="COUPON-99")
    calibration_reads.add(conn, calibration_reads.Reference(**extra))

    latest = recognition.latest_acceptance(conn)
    assert latest["id"] == acceptance["id"]
    assert latest["stale"] is True
    assert latest["fresh"] is False
    with pytest.raises(DomainError, match="stale"):
        recognition.publish_validated(conn)

    # 重算后才能发布。
    renewed = recognition.evaluate_acceptance(conn)
    assert renewed["stale"] is False
    assert renewed["sample_count"] == 73
    recognition.publish_baseline(conn)  # 先有一版已发布
    published = recognition.publish_validated(conn)
    assert published["kind"] == "validated"
    assert recognition.latest_acceptance(conn)["fresh"] is True


def test_legacy_reads_need_coupon_before_validated_version(conn):
    insert_corpus(conn)
    # 模拟无试片号的旧样。
    conn.tables["calibration_reads"].append({
        "serial": "READ-LEGACY", "texture": .2, "contrast": .3, "shape_separation": .4,
        "ink_saturation": .5, "recognized": False, "coupon": None,
    })
    baseline = recognition.publish_baseline(conn)
    assert baseline["sample_count"] == 73  # 初版照单全收现用读样。

    acceptance = recognition.evaluate_acceptance(conn)
    assert acceptance["sample_count"] == 72  # 留一验收只看带试片号的读样。
    recognition.publish_baseline(conn)
    validated = recognition.publish_validated(conn)
    assert validated["sample_count"] == 72

    # 补齐试片号后旧样才进新版，且补齐动作同样作废旧验收。
    calibration_reads.backfill_coupon(conn, "READ-LEGACY", "COUPON-09")
    assert conn.execute(
        "SELECT coupon FROM calibration_reads WHERE serial=%s", ("READ-LEGACY",),
    ).fetchone()["coupon"] == "COUPON-09"
    assert recognition.latest_acceptance(conn)["stale"] is True
    recognition.evaluate_acceptance(conn)
    recognition.publish_validated(conn)
    assert recognition.current_published(conn)["sample_count"] == 73


def test_failed_acceptance_blocks_release(conn):
    insert_corpus(conn, noise=0.45)
    acceptance = recognition.evaluate_acceptance(conn)
    assert acceptance["passed"] is False
    recognition.publish_baseline(conn)
    with pytest.raises(DomainError, match="0.6"):
        recognition.publish_validated(conn)
    # 验收不达标时仍只有初版可用于筛牌。
    assert recognition.current_published(conn)["kind"] == "legacy_baseline"


def test_screening_pins_version_at_enqueue_and_keeps_it_across_release(conn):
    seed_bay_and_crop(conn)
    insert_corpus(conn)
    first = recognition.publish_baseline(conn)
    recognition.evaluate_acceptance(conn)
    second = recognition.publish_validated(conn)
    # 再发一版，保证当前发布版与最初钉版不同。
    recognition.evaluate_acceptance(conn)
    third = recognition.publish_validated(conn)

    marker = designs.issue(
        conn, "LOT-MINT",
        designs.Print(
            code="MARK-TRI", symbol="triangle", texture=.3, contrast=.95,
            shape_separation=.94, ink_saturation=.7,
        ),
        "operator",
    )
    pinned = recognition.pin_for_screening(conn)
    assert pinned == third["id"]

    # 模拟 worker：任务载荷里的钉版不会因新发布而改变。
    screening = tasks.run(conn, "marker_screen", {"marker": "MARK-TRI", "recognition_version_id": pinned})
    result = screening["result"]
    assert result["recognition_version_id"] == third["id"]
    assert result["recognition_version"] == third["version"]
    assert result["version_kind"] == "validated"
    assert screening["recognition_version"] == third["id"]
    assert marker["code"] == "MARK-TRI"

    # 再发一版后，旧筛牌结果仍指向它接单时的版本（整版读样冻结在版本内）。
    recognition.evaluate_acceptance(conn)
    newest = recognition.publish_validated(conn)
    stored = assessments.get(conn, screening["id"])
    assert stored["result"]["recognition_version_id"] == third["id"]
    assert newest["id"] != third["id"]
    assert relieff.corpus_hash(third["reads"]) == third["corpus_sha256"]


def test_screening_without_published_version_is_rejected(conn):
    insert_corpus(conn)
    with pytest.raises(DomainError, match="No recognition corpus version is published"):
        recognition.pin_for_screening(conn)


def test_publish_requires_both_classes_in_holdout(conn):
    # 全部为同一结局时 ReliefF 拟合直接拒绝。
    insert_corpus(conn)
    for row in conn.tables["calibration_reads"]:
        row["recognized"] = True
    with pytest.raises(DomainError):
        recognition.evaluate_acceptance(conn)
