"""Guard the migration SQL for the versioning and pinning contract."""
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "040_recognition_versions.sql"
SQL = MIGRATION.read_text()


def test_migration_shapes():
    assert "ALTER TABLE calibration_reads ADD COLUMN coupon text" in SQL
    assert "CREATE TABLE recognition_acceptances" in SQL
    assert "CREATE TABLE recognition_versions" in SQL
    # 同一时刻最多一版已发布。
    assert "recognition_versions_single_published" in SQL
    assert "WHERE published" in SQL
    # 筛牌钉版外键。
    assert "ALTER TABLE marker_screenings ADD COLUMN recognition_version" in SQL
    assert "REFERENCES recognition_versions(id)" in SQL
    # 作废旧验收的标记列。
    assert "stale boolean NOT NULL DEFAULT false" in SQL
