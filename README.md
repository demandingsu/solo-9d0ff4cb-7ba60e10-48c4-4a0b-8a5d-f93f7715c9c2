# 展板翻面钻孔 · 垫条摆放工作台（Flask + SQLite + Docker Compose）

木工在展板一面已装了部分凸出五金、翻到另一面钻孔前，需要先判断工作台的两根
垫条要不要挪。本工具录入**板宽 / 板高 / 两根等宽垫条的宽度**、两面**凸出五金的
横向范围**与各面**待钻孔**（孔心 + 孔径，孔号按面编排），按下列几何规则给出
**两套垫条摆法**，并支持回填实钻后按余孔自动刷新。数据全部保存在 SQLite。

## 快速开始（Docker Compose，推荐）

```bash
docker compose up --build
```

启动后浏览器打开：

- 演示入口：<http://localhost:8000>（同时映射了 <http://localhost:5000>）
- 右上角「⚡ 一键生成演示工作台」会创建一块板宽 1000 mm、垫条宽 60 mm、两面各
  4 孔 / 各 2 段五金的演示案例：
  - **方案一（两面各钻最多）**两面各钻 4 孔、合计 8 孔，翻面只挪 **1 根**（右垫条
    640 → 900 mm，左垫条不动）；
  - **方案二（翻面两根都不挪）**同一组摆放躲开两面五金，两面合计最多 **7 孔**
    （正面 4 + 背面 3，背面最右孔收不进来）。

SQLite 数据库持久化在宿主机 `./data/batten_plan.db`（挂载到容器 `/data`），
`docker compose down` 后数据保留；如需清空可删除 `./data/batten_plan.db*` 或在
网页里删除工作台。

健康检查：`curl http://localhost:8000/api/health`。

## 本地运行（不用 Docker）

```bash
python3 -m pip install -r requirements.txt   # Flask / gunicorn
python3 -m app.server                          # 默认 0.0.0.0:5000
# 数据库路径可用环境变量 DB_PATH 覆盖，默认 ./data/batten_plan.db
```

容器启动命令等价于：

```bash
gunicorn -w 1 --threads 8 -b 0.0.0.0:5000 --timeout 60 app.server:create_app()
```

单进程多线程是为了 SQLite 演示场景避免多 worker 写竞争（已开 WAL 与 busy_timeout）。

## 自测

```bash
# 25 个 unittest（引擎 17 + Flask test client / 临时 SQLite 8），仅需 Flask
python3 -m unittest discover -s tests -v

# 交付自测脚本：引擎断言；设置 BASE_URL 后追加在线 HTTP 冒烟
python3 scripts/selfcheck.py
BASE_URL=http://127.0.0.1:5000 python3 scripts/selfcheck.py
```

本次交付前的实测结果见文末「自测结果」。

## 目录结构

```
app/
  engine.py      # 纯核心：校验、垫条可行域（开区间扣除）、候选点枚举、两套摆法选优
  db.py          # SQLite schema、连接、仓储、方案版本快照
  server.py      # Flask 页面与 JSON API（create_app 工厂）
  demo.py        # 一键演示案例数据
templates/index.html   # 单页工作台（录入 + 横向布置图 + 两套方案 + 实钻 + 版本弹窗）
static/app.js          # 原生 JS 交互（无构建步骤）
static/styles.css
tests/           # test_engine.py / test_api.py（unittest）
scripts/selfcheck.py
Dockerfile  docker-compose.yml  requirements.txt
```

## 业务规则与算法

### 坐标与翻面

- 所有单位 mm。板沿**竖直边翻面**，两次摆放都把**板左缘对准台面同一条基准线**。
- 每面的五金范围、孔心都「从**该面所见的左边**量起」。翻面只是把板绕竖轴转 180°，
  该面所见左缘在两次摆放里都对准同一条台面基准线，因此两面的所见左缘坐标在台面
  坐标系里天然重合——五金与孔位范围**直接比较，无需做 `W − x` 镜像**。

### 录入校验（服务端一次性收集全部中文错误）

- 板宽 / 板高 / 垫条宽为正的有限数；两根垫条宽度之和不得超过板宽；
- 五金段必须有合法面别（front/back）、右缘 > 左缘、范围落在板宽内；
- 孔心 / 孔径为正，孔口圆盘（半径 = 孔径/2）须完整落在板内（允许贴板边）。

### 垫条可行域

- 左垫条区间 `[l, l+b]` 整体在左半区：`0 ≤ l` 且 `l+b ≤ W/2`（可贴板左缘、可压中线）；
  右垫条区间 `[r, r+b]` 整体在右半区：`W/2 ≤ r` 且 `r+b ≤ W`（可贴板右缘）。
- 垫条与朝下五金 `[a, c]` **严格内部重叠**的条件是 `e < c 且 e+b > a`，即垫条左缘
  `e` 的禁域为开区间 `(a−b, c)`。从半区基础闭区间里逐段扣除所有禁域，得到可行
  闭区间；**贴边**（`e+b = a` 或 `e = c`）落在禁域端点上，按题意合法并保留（含退化为
  单点的贴边位置）。

### 可钻孔判定

某面朝上（另一面朝下）时，一个孔列入这一趟可钻，当且仅当：

1. **孔口整个落在两根垫条内沿之间**：`l+b ≤ 孔左缘` 且 `孔右缘 ≤ r`（边界相切算落入）；
2. 该孔**尚未实钻**（`drilled` 为假）。已实钻的孔从两套方案的可钻清单中剔除。

### 候选点枚举（保证不漏最优解）

可钻孔数只在「垫条内沿扫过某个孔口边界」或「垫条贴到五金 / 半区边界」时发生变化。
因此对每根垫条收集：可行域端点、五金禁域端点（贴边点）、相关孔口边界点
（左垫条取 `孔左缘−b`，右垫条取 `孔右缘`），过滤出可行点后做笛卡尔积枚举全部
代表性摆放。已用 1 mm 网格独立暴力穷举对照，最优孔数 / 挪条数完全一致。

### 两套摆法

- **方案一 `max_each`（两面各钻最多，同数少挪）**：每一面独立取该趟可钻孔数最多的
  摆放；两面都达到各自最大值的前提下，在所有最优摆放组合里选翻面需要挪动的垫条
  根数最少的（再并列按位置字典序确定，保证结果稳定可复现）。挪条判定：左右垫条
  两面左缘分别比较，不同即记一根。
- **方案二 `fixed`（翻面两根都不挪，合计最多）**：同一组左右垫条必须同时躲开两面
  五金（取两面五金合并后的可行域），在公共摆放里选两面合计可钻孔数最大者；挪条数
  恒为 0。
- 任一方案不存在合法摆放时 `feasible=false`，并给出具体中文诊断（哪一侧垫条被哪面
  五金占满 / 两面公共位置为空）。

### 实钻回填与版本快照

- `POST /api/holes/<id>/drilled`：把该孔标记为已钻（幂等，重复登记返回
  `already_drilled`），追加 `drill_audit` 流水（只增），把当前 `active` 方案置为
  `retired`（`retired_reason=replan:drilled`），再按余孔重新计算两套摆法写入新版本
  （`active` 或 `infeasible`）。新增 / 删除五金或孔、修改板宽 / 垫条宽也会触发同样的
  停用 + 重算流程。前端版本历史可打开弹窗查看任意旧版快照。

## 主要 HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/workbenches` | 工作台列表（含最新两套方案合计孔数） |
| POST | `/api/workbenches` | 新建工作台（校验并计算 v1 两套摆法） |
| POST | `/api/demo/workbenches` | 创建一键演示工作台 |
| GET | `/api/workbenches/<id>` | 完整详情（五金、孔、实钻、方案版本、流水） |
| PATCH | `/api/workbenches/<id>` | 修改名称 / 板宽 / 板高 / 垫条宽（重算） |
| DELETE | `/api/workbenches/<id>` | 删除工作台（级联） |
| POST | `/api/workbenches/<id>/hardware` | 追加一段五金（校验 + 重算） |
| DELETE | `/api/hardware/<id>` | 删除五金段并重算 |
| POST | `/api/workbenches/<id>/holes` | 追加一个孔（校验 + 重算） |
| DELETE | `/api/holes/<id>` | 删除孔并重算 |
| POST | `/api/holes/<id>/drilled` | 登记实钻（幂等；剔除余孔 + 停用旧表 + 重算） |
| POST | `/api/workbenches/<id>/plans` | 手动重新计算 |
| GET | `/api/plans/<plan_id>` | 查看某一方案版本快照（含已停用旧表） |

错误响应统一为 `{"ok": false, "error": "...", "errors": [...]}`（400/404）。

## 自测结果（本次环境实测）

- `python3 -m unittest discover -s tests`：**25/25 通过**
  （引擎 17 项 + API/持久化/工作流 8 项；含半区可行域、开区间禁域贴边点保留、
  贴边合法 / 内部重叠非法、相切落入、演示案例方案一 8 孔挪 1 根与方案二不挪 7 孔、
  实钻剔除与版本停用、半区占满两套皆摆不成、公共位置为空仅方案二摆不成、
  同数少挪优先、跨面共用内部点 0 挪、合并五金不得吞掉跨面贴边端点、
  400/404、跨应用实例 SQLite 持久化）。
- `scripts/selfcheck.py` 引擎断言 **10 项**：全部通过；`BASE_URL` 指向真实运行的
  Flask 后追加 **13 项**在线 HTTP 冒烟同样全部通过（健康检查、演示建台、两套方案
  数值、实钻刷新、幂等登记、400 校验、静态资源、列表回读），合计 **23 项**。
- 候选点枚举与独立 **5 mm 网格暴力穷举**随机对照 **220 块板**：两面各自最大孔数、
  最少挪条数、不挪方案合计最大值全部一致（几何对齐到网格以保证严格可比）。
- `node --check static/app.js`、`python -m py_compile` 全部源码通过。
- 另以 Flask 内置服务器按容器 CMD 的应用工厂形态（`create_app()`）启动，
  `/api/health`、`POST /api/demo/workbenches`、实钻刷新、摆不成诊断均正常。

## 未完成项 / 已知限制

- 本交付沙箱**没有 Docker 守护进程且当前用户非 root、无 pip**，因此未能在此环境
  实际执行 `docker compose up --build` 与构建镜像；已用等价方式验证：Compose 文件
  语法与端口 / 卷挂载、容器启动命令（gunicorn + 应用工厂）实测可用、依赖版本与
  `requirements.txt` 兼容（本地用解压 wheel 的 Flask 3.1.x 跑通全部测试）。在有
  Docker 的环境执行 `docker compose up --build` 即可端到端验证。
- 未做真实浏览器截图 / 像素级视觉走查；前端为无构建原生 JS，已通过 `node --check`
  语法校验与逻辑走查，不同浏览器兼容性未逐一验证。
- 垫条沿板高方向通长摆放，题目只给横向五金范围，故模型只规划**横向左缘位置**，
  不涉及纵向垫条长度 / 分段。
- 单用户本地演示定位，无登录 / 多租户 / 并发锁；SQLite + 单 gunicorn 进程多线程
  足以覆盖演示与小规模木工工位使用。
- 未配置 CI；测试通过 `python3 -m unittest` 或 `scripts/selfcheck.py` 运行。
