# 松雨调香学堂·训练香样盒配样

松雨调香学堂每期为三间教室编配可反复领用的嗅辨训练样盒。教务用盲评量表排除几乎重复的香样、记录遗漏香型并签发瓶位清单。

## 业务流程

1. 08:30 评香老师从 aroma_panel_nov.csv 导入三组课件香样的六维盲评均分。
2. 08:45 教务核对柑橘、花香、木香三组参考瓶，0–10 分量表沿用本期题卡。
3. 09:10 用本期课堂样瓶评估二维香型地图，保留独立参考瓶计算应力与覆盖门槛。
4. 09:20 将 4 个瓶位交给最能代表受支持香型的候选瓶，并保留被替代瓶的编码。
5. 09:30 将 SR-NEW-01 松柏类未覆盖样瓶与 SR-W-OD 木香偏离样交还双人盲评。
6. 10:00 教具管理员复核并导出瓶位与覆盖缺口，按清单为三间教室贴签。

参考盲评的六个维度按训练标准差缩放后计算欧氏距离，以最多均匀抽取 192 瓶训练参考作经典 MDS 地标，经双中心化求二维坐标，新瓶用样本外投影。按整瓶留出的样本报告相对距离应力，并由留出样本最近邻的 95% 分位定义原空间覆盖门槛。配样先保留香型间隔，再按远点优先填充。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19543/healthz
```

示例配置启用模拟数据，适用于 localhost。API 文档位于
`http://127.0.0.1:19543/docs`。Python 必须为 **3.11.2**。
五个服务使用同一套 Compose，FastAPI 和计算 worker 共用 Python 镜像，
NGINX 提供本机 HTTP 入口，PostgreSQL 保存数据版本、计算和签审，Redis 提供 worker 唤醒与登录限流。

| 角色 | 演示账号 | 操作 |
|---|---|---|
| analyst | analyst@demo.local | 上传 CSV，提交异步计算 |
| reviewer | reviewer@demo.local | 查看审计，复核签发或退回 |
| viewer | viewer@demo.local | 查看数据、结果及签发清单 |

密码均为 `Yangfan-demo-2026`。通过 `POST /api/auth/login` 取得 JWT，
其余业务请求设置 `Authorization: Bearer <token>`。
`docker compose exec -T backend python -m scripts.seed_demo` 可重复初始化演示账号和快照。
独立部署时更新 `JWT_SECRET`、`DB_PASSWORD`，并将 `SEED_DEMO` 设为 `false`。

## 接口

| 流程 | 请求 |
|---|---|
| 读取字段与业务说明 | `GET /api/profile` |
| 读取样本版本和记录 | `GET /api/datasets`、`GET /api/datasets/{dataset_id}/rows` |
| 导入版本 | `POST /api/datasets`，请求体 UTF-8 CSV，头 `Content-Type: text/csv` 与 `X-Dataset-Name` |
| 提交计算 | `POST /api/runs`，JSON 为 `{"dataset_id":"…","options":{}}` |
| 轮询实算和查阅交接清单 | `GET /api/runs/{run_id}`、`GET /api/plans/{run_id}` |
| 记录复核 | `POST /api/plans/{run_id}/review`，JSON 为 `{"decision":"approved","note":"已核对明细"}`，退回用 `returned` |
| 请求期末盲考判卷单 | `POST /api/plans/{run_id}/grading`，同场重复提交只返回同一单，不重复出单 |
| 查阅判卷单 | `GET /api/plans/{run_id}/grading`（状态 `queued`/`running`/`succeeded`/`failed`） |
| 导出已签发的工作清单与签字版判卷单 | `GET /api/plans/{run_id}/export` |

### 期末盲考判卷单

老师请学员凭六项读数（fresh、green、floral、woody、spice、sweet）认出同香型的参考瓶，
题卡保留原始小数。基础班与进阶班共用同一种判法：

1. 只在与考瓶同一 `accord` 的参考瓶（`cohort=history`）中比对，跨香型不认；
2. 六个维度按题卡原始小数**逐位精确比对**，六项全等才算同分瓶——不做距离换算、
   不设容差，仅差十亿分之一分（1e-9）也是不同读数；
3. 同分瓶恰有一瓶时，该瓶为唯一答案，本题**计分**；
4. 同分瓶为零瓶或多于一瓶时，本题**不计分**；判卷单列全所有同分瓶号，
   并注明“若计分，填任一同分瓶号均算答对”。

基础班靠每道计分题获得一次香谱考核机会；进阶班以同一成绩选拔能辨出单瓶的学员，
同分瓶不唯一的题没有加试，统一按不计分处理。

判卷单由 worker 异步出单，租约过期的在途单可被接班 worker 接管，同一场只有一张单。
reviewer 签审通过时冻结签字快照：此后迟到的判卷记录改不了已签答案，
查看与导出的瓶号、计分决定一律照签字版本。960 瓶参考、40 瓶考样的整场出单在两秒内完成。

数据导入按内容哈希去重。CSV 须包含下列字段和唯一的 `case_id`。
`cohort` 接受 `history`（参考或训练）和 `candidate`（待计算）。

| 字段 | 类型 |
|---|---|
| `accord` | category |
| `fresh` | number |
| `green` | number |
| `floral` | number |
| `woody` | number |
| `spice` | number |
| `sweet` | number |

## 模型参数

- `kit_slots` 训练样盒最多瓶位数，整数 1–12，默认 4

计算状态为 `queued`、`running`、`succeeded`、`failed`。
计算失败通过 run 的 `error` 返回，修正输入后可提交新 run。
种子由 `backend/src/business/demo.py` 生成，模型拟合与业务分流位于 `backend/src/business/`。
底层 API、存储和签审在 `backend/src/`，镜像启动与演示数据初始化位于 `backend/`。
本地开发可在 `backend/` 下安装 `requirements.txt`，设置 Compose 中的四个连接及认证变量并运行
`uvicorn src.main:app` 和 `python -m src.worker`。

停止栈用 `docker compose down`。项目采用 [MIT](LICENSE)。
