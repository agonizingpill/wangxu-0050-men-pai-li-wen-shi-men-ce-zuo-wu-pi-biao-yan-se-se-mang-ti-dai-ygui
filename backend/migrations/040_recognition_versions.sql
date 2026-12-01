-- 校准试片号：同一张试片的多次读样共享 coupon，留一验收按 coupon 整组留出。
ALTER TABLE calibration_reads ADD COLUMN coupon text;
CREATE INDEX calibration_reads_coupon_idx ON calibration_reads(coupon);

-- 逐张留出试片（leave-one-coupon-out）的验收记录。源读样一旦变更即作废重算。
CREATE TABLE recognition_acceptances(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corpus_sha256 text NOT NULL,
    sample_count integer NOT NULL,
    coupon_count integer NOT NULL,
    folds jsonb NOT NULL,
    recognized_recall double precision NOT NULL,
    unrecognized_recall double precision NOT NULL,
    passed boolean NOT NULL,
    stale boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 已发布的整版读样。发布后不可变，筛牌按发布时刻钉版。
CREATE TABLE recognition_versions(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version text NOT NULL UNIQUE,
    kind text NOT NULL CHECK(kind IN('legacy_baseline','validated')),
    corpus_sha256 text NOT NULL,
    sample_count integer NOT NULL,
    coupon_count integer NOT NULL,
    weights jsonb NOT NULL,
    span jsonb NOT NULL,
    smallest jsonb NOT NULL,
    reads jsonb NOT NULL,
    acceptance bigint REFERENCES recognition_acceptances(id),
    accepted boolean NOT NULL,
    published boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- 同一时刻最多只有一版处于已发布状态。
CREATE UNIQUE INDEX recognition_versions_single_published ON recognition_versions((1)) WHERE published;

-- 筛牌钉住接单时已发布的整版读样；排队跨过发布也不换版。
ALTER TABLE marker_screenings ADD COLUMN recognition_version bigint REFERENCES recognition_versions(id);
