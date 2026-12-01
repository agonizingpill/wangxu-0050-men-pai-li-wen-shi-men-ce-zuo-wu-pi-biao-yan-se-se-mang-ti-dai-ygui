"""Synthetic feature trial corpus and one physically occupied greenhouse bay."""
from domain import recognition


def seed(conn):
    conn.execute("INSERT INTO bays VALUES('BAY-A01','Pine-east','03') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO crops VALUES('LOT-MINT','BAY-A01','Mint','2026-11-25') ON CONFLICT DO NOTHING")
    conn.execute(
        "INSERT INTO marker_prints VALUES('MARK-OLD','LOT-MINT','circle',.3,.6,.4,.7,'active','operator') "
        "ON CONFLICT DO NOTHING"
    )
    conn.execute("INSERT INTO bay_mounts VALUES('BAY-A01','MARK-OLD','CLIP-OLD') ON CONFLICT DO NOTHING")
    with conn.cursor() as cursor:
        corpus = []
        # 8 张校准试片，每张 9 条读样；同试片的读样在留一验收中整体留在同一折。
        for n in range(72):
            texture = ((n * 7) % 23) / 22
            contrast = ((n * 13) % 37) / 36
            shape = ((n * 19) % 35) / 34
            saturation = ((n * 11) % 27) / 26
            recognized = contrast + shape * .82 + texture * .18 > .94
            coupon = f"COUPON-{n // 9 + 1:02d}"
            corpus.append((f"READ-{n:03}", texture, contrast, shape, saturation, recognized, coupon))
        cursor.executemany(
            "INSERT INTO calibration_reads VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", corpus,
        )
    # 演示环境直接冻结初版并跑留一验收，保证筛牌接口开箱即可钉版。
    if conn.execute("SELECT 1 FROM recognition_versions WHERE published LIMIT 1").fetchone() is None:
        recognition.publish_baseline(conn)
        recognition.evaluate_acceptance(conn)
