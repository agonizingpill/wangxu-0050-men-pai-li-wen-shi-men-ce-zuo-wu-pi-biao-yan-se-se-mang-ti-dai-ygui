# 门牌理 · 温室门侧作物批标颜色色盲替代

松东社区温室用门侧批牌区别同一屋内的托盘和入棚批号。三名值班员发现强光会冲淡底色，低对比印品在昏暗处常被认错，临时用新牌叠盖旧牌让接班人难以追溯。本 API 结合读样历史筛选有辨别力的印面特征，实际试读覆盖两类辨色能力和两种光线，最后由场地主任核验实物拔牌和安装。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18629/health
docker compose down -v --remove-orphans
```

网关 18629，API 19629，PostgreSQL 18129。Python 3.11/FastAPI 负责接口，任务进程读取 PostgreSQL 队列，Redis 负责心跳，Nginx 转发 HTTP JSON。接口契约在 `GET /openapi.json`。本机可在 `backend` 安装 requirements 并配置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`PROJECT_ID`，运行 `uvicorn main:app` 和 `python -m core.queue_worker`。示例设置启用 `SEED_DEMO`。账户 admin、operator、viewer，口令依次为 admin-wangxu-demo、operator-wangxu-demo、viewer-wangxu-demo。管理员可登记校准和签安装，操作员登记田批和现场凭据，三角色查询批牌状态。

1. 09:00 查松东棚 `BAY-A01`，原薄荷标签 `MARK-OLD` 占 03 槽。
2. 09:10 印制三角形 `MARK-TRI`，对比 0.95、轮廓区分 0.94。
3. 09:30 使用 72 条已标记辨认训练衡量印面特征，通过后送门口。
4. 10:10 先做正常辨色读者两种光线，在受限辨色读者昏暗条件下出现圆形误读，系统拒绝签装。
5. 10:45 找第二位受限辨色读者补纯图形检查，识别为三角形。
6. 11:05 管理员核对旧牌取下，登记 `CLIP-NEW` 与 `WIT-014`，事务内旧牌退出，新牌唯一占槽。

ReliefF 对四列分别按训练范围缩放，按查询样本的五个同类近邻与五个异类近邻的平均位差估计权重。候选只使用正权特征做五近邻参考表决，成功率至少 0.6 才进入实际试读签装。凭据关联原训练摘要和实际印片。同一槽位通过 PostgreSQL 行锁串行落位。印片枚举在迁移 010 和 `domain/designs.py`，读样条件和分组记在迁移 020 及 `domain/site_reads.py`。演示作物和读者数据均为合成。许可证见 LICENSE。

## 校准读样的版本与验收

同一张校准试片（coupon）被读好几遍时，若把这些读样拆进训练集和验收集，识别率会被同试片近邻虚报。系统因此按试片号（`coupon`）治理读样与发布（迁移 040、`domain/recognition.py`、`domain/relieff.py`）：

- **初版读样**：`POST /recognition/versions/baseline` 把现用读样原样冻结为 `legacy_baseline`，不要求试片号，系统先有可筛牌的整版。
- **补齐试片号**：新增读样必须带 `coupon`；旧样经 `POST /calibration-reads/{serial}/coupon` 补齐后才进入新版，未补齐的样不参与留一验收也不进新版。
- **逐张留出试片验收**：`POST /recognition/acceptance` 对每张试片整组留出，用其余试片学 ReliefF 权重，再判完留出试片的每一条读样；能认、不能认两类各自判对至少六成（0.6）才算通过，明细按折返回。
- **作废重算**：源读样新增或改试片号会把既有验收标记 `stale`，`GET /recognition/acceptance/latest` 的 `fresh` 变为 false；作废状态下发布新版会被拒绝，必须重算验收。
- **发布新版**：`POST /recognition/versions` 仅在最新验收未作废且两类召回达标时发布 `validated` 版本，发布是原子切换，同一时刻最多一版 `published`（部分唯一索引保证）。
- **筛牌钉版**：`POST /markers/{code}/screening` 在接单时刻把当前已发布版本 id 钉进任务载荷；worker 只按钉版冻结的整版读样（含权重、缩放和样本快照）计算，排队期间跨过新发布也不换版。
- **版本可查**：`GET /recognition/versions`、`GET /recognition/versions/current` 列版本与当前发布版；`GET /screenings/{id}` 的结果带 `recognition_version`、`recognition_version_id` 和 `version_kind`，可直接查这次筛判用的是哪版。

本机无 PostgreSQL 服务端时可用 `python -m pytest tests/` 跑领域测试：留一验收数学、版本发布/作废/钉版流程在内存假连接上验证，迁移 SQL 的结构约定由 `tests/test_migration_contract.py` 守护。
