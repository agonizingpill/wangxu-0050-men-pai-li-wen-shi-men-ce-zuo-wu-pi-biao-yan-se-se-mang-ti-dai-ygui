"""Versioned recognition corpus: LOCO acceptance, immutable releases and pinned screening.

流程要点（对应业务约定）：

* 现用读样直接冻结为 ``legacy_baseline`` 初版，不要求试片号，供系统立即筛牌。
* 旧样补齐试片号后才能进新版；新版先跑逐张留出试片（leave-one-coupon-out）
  验收，能认、不能认两类各判对至少六成（``PUBLISH_THRESHOLD``）才允许发布。
* 源读样一旦增改，既有验收会被标记 ``stale``，发布前必须重算。
* 发布是原子切换：同一时刻最多一版 ``published``；筛牌在接单时刻钉住当时已
  发布的整版读样，之后排队期间即使有新版发布也不换版。
"""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import calibration_reads, relieff
from domain.designs import FEATURES


def _json(values):
    return {name: round(float(value), 6) for name, value in zip(FEATURES, values, strict=True)}


def _frozen_records(version):
    return version["reads"]


def evaluate_acceptance(conn):
    """对当前已带试片号的读样跑留一验收并落库；源数据变更后重算得到新记录。"""
    records = calibration_reads.load_coupon_reads(conn)
    result = relieff.loco(records)
    return conn.execute(
        "INSERT INTO recognition_acceptances"
        "(corpus_sha256,sample_count,coupon_count,folds,recognized_recall,unrecognized_recall,passed) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (result["corpus_sha256"], result["sample_count"], result["coupon_count"], Jsonb(result["folds"]),
         result["recognized_recall"], result["unrecognized_recall"], result["passed"]),
    ).fetchone()


def latest_acceptance(conn):
    row = conn.execute(
        "SELECT * FROM recognition_acceptances ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise DomainError(404, "No recognition acceptance has been run")
    current_hash = relieff.corpus_hash(calibration_reads.load_coupon_reads(conn))
    row = dict(row)
    row["fresh"] = (not row["stale"]) and row["corpus_sha256"] == current_hash
    return row


def publish_baseline(conn):
    """把现用读样原样冻结为初版（无试片号也可），系统由此具备可筛牌的版本。"""
    records = calibration_reads.load(conn)
    fitted = relieff.fit(records)
    version = _next_version_label(conn)
    return _insert_version(
        conn, kind="legacy_baseline", records=records, fitted=fitted,
        acceptance=None, accepted=True, version=version,
    )


def publish_validated(conn):
    """用最新留一验收发布新版；验收必须基于当前数据且两类召回都达标。"""
    acceptance = latest_acceptance(conn)
    if not acceptance["fresh"]:
        raise DomainError(409, "Acceptance is stale after source data changes; rerun acceptance before publishing")
    if not acceptance["passed"]:
        raise DomainError(
            409,
            "Both recognition classes must reach at least 0.6 leave-one-coupon-out recall before release",
        )
    records = calibration_reads.load_coupon_reads(conn)
    if relieff.corpus_hash(records) != acceptance["corpus_sha256"]:
        raise DomainError(409, "Acceptance does not match the current calibration corpus")
    fitted = relieff.fit(records)
    return _insert_version(
        conn, kind="validated", records=records, fitted=fitted,
        acceptance=acceptance["id"], accepted=True, version=_next_version_label(conn),
    )


def _next_version_label(conn):
    row = conn.execute("SELECT count(*) AS n FROM recognition_versions").fetchone()
    return f"READ-V{row['n'] + 1:03d}"


def _insert_version(conn, *, kind, records, fitted, acceptance, accepted, version):
    digest = relieff.corpus_hash(records)
    coupon_count = len({r["coupon"] for r in records if r.get("coupon")})
    with conn.transaction():
        conn.execute("UPDATE recognition_versions SET published=false WHERE published")
        return conn.execute(
            "INSERT INTO recognition_versions"
            "(version,kind,corpus_sha256,sample_count,coupon_count,weights,span,smallest,reads,"
            "acceptance,accepted,published) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true) RETURNING *",
            (version, kind, digest, len(records), coupon_count, Jsonb(_json(fitted["weights"])),
             Jsonb(_json(fitted["span"])), Jsonb(_json(fitted["smallest"])), Jsonb(records),
             acceptance, accepted),
        ).fetchone()


def list_versions(conn):
    return conn.execute(
        "SELECT id,version,kind,corpus_sha256,sample_count,coupon_count,acceptance,accepted,published,created_at "
        "FROM recognition_versions ORDER BY id"
    ).fetchall()


def get_version(conn, version_id):
    row = conn.execute("SELECT * FROM recognition_versions WHERE id=%s", (version_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Recognition version not found")
    return row


def current_published(conn, *, lock=False):
    sql = "SELECT * FROM recognition_versions WHERE published=true"
    row = conn.execute(sql + (" FOR UPDATE" if lock else "")).fetchone()
    if row is None:
        raise DomainError(409, "No recognition corpus version is published yet")
    return row


def pin_for_screening(conn):
    """筛牌接单时钉住当前已发布版本，返回版本 id。"""
    return current_published(conn, lock=True)["id"]


def screen_marker(conn, marker, version_id):
    """用钉版的整版读样（含权重、缩放与冻结样本）对印面表决。"""
    version = get_version(conn, version_id)
    frozen = _frozen_records(version)
    result = relieff.screen(marker, frozen)
    result["recognition_version_id"] = version["id"]
    result["recognition_version"] = version["version"]
    result["version_kind"] = version["kind"]
    return result
