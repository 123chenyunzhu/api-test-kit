# api-test-kit

接口 + 数据库的自动化测试套件，被测对象是 [workorder-platform](https://github.com/123chenyunzhu/workorder-platform)（工单与客户管理后台，Spring Boot 3 + MySQL）。

40 条用例，`pytest + requests` 打接口，`PyMySQL` 直连数据库断言落库字段，Allure 出报告，GitHub Actions 每晚 UTC 18:00 跑一次。

这套东西补的是「接口 + 数据库」这一层：UI 回归证明用户点得动，接口测试证明服务守规矩，SQL 断言证明数据真的落对了。

---

## 1. 一次运行的结论（2026-11-30，被测 commit `b8351c5`）

| 总数 | 通过 | 失败 | 跳过 |
|---|---|---|---|
| 40 | 36 | 4 | 0 |

4 条失败收敛成 3 个缺陷：关键词 `%` 被当成通配符（命中全表）、建单接口没有幂等（重复提交产生重复工单）、账号停用后旧 token 仍可访问。详见 [docs/defect-report.md](docs/defect-report.md)。

---

## 2. 快速开始

```powershell
# 1. 依赖
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. 配置（复制后按自己的环境改）
copy .env.example .env

# 3. 被测服务和数据库要已经起来：
#    后端 http://127.0.0.1:8080（Flyway 会自动建表灌种子数据）
#    MySQL 8.x，库名 workorder
#    起法见第 6 节

# 4. 跑
.\.venv\Scripts\python -m pytest

# 5. 出报告
allure generate allure-results -o allure-report --clean
allure open allure-report
```

只想跑某一类：

```powershell
.\.venv\Scripts\python -m pytest -m auth          # 鉴权与权限
.\.venv\Scripts\python -m pytest -m idempotency   # 幂等与导出
.\.venv\Scripts\python -m pytest tests/test_04_state.py -k concurrent
```

---

## 3. 目录

```
api-test-kit/
├── conftest.py                  # 环境、账号、数据库、造数工厂、失败现场留存
├── pytest.ini                   # 用例分类标记与 Allure 输出目录
├── kit/
│   ├── config.py                # 全部外部依赖走环境变量，代码里不写地址和密码
│   ├── client.py                # requests 封装：token、超时、请求快照（进报告）
│   ├── db.py                    # PyMySQL 直连 + 常用查询
│   ├── data.py                  # 带 run_id 的造数，脏数据一眼能认出来
│   └── jwt_forge.py             # 自签过期票，只为验证「过期必须被拒」
├── tests/                       # 40 条用例，按关注点分五个文件
├── exploratory/probe_findings.py# 探索性验证：确认「疑似缺陷」是否真的成立
├── allure/categories.json       # 失败分类：业务缺陷 / 环境问题 / 用例问题
├── docs/defect-report.md        # 缺陷报告
└── .github/workflows/api-nightly.yml
```

---

## 4. 40 条用例在测什么

| 类别 | 条数 | 用例 | 断言层次 |
|---|---|---|---|
| 鉴权 | 9 | 登录成功/密码错/用户不存在同一错误码/空白用户名/无 token/签名被改/过期票/EMPLOYEE 越权/账号停用后旧票 | 状态码 + 业务码 + 统一返回体 |
| 建单 | 9 | 正向字段/落库一致性/CREATED 时间线/标题 120 与 121/描述 4001/空白标题/非法优先级/停用客户 | 接口 + SQL |
| 查询分页 | 8 | 默认分页/size 100 与 101/page=0/翻页不重不漏/EMPLOYEE 数据边界/sortBy 白名单/`%` 字面量 | 接口 + SQL 对照 |
| 状态机 | 8 | 认领/重复认领/空结论/重复验收/他人名下/终态再流转/评论落库/并发验收 | 接口 + SQL + 并发 |
| 幂等与导出 | 6 | 重复提交/幂等键/导出响应头/导出行数=列表 total/导出忽略分页/导出数据边界 | 接口 + SQL + 解析 xlsx |

边界值只挑会出事的那几个：`120/121`、`100/101`、`page=0`、空串、枚举外的值、终态、并发。

---

## 5. 数据库断言怎么写的

接口返回 200 只说明「它说它写了」。要证明写了，只有一条路：绕开业务代码直接查表。

```python
row = ticket_row(db, ticket_id)          # SELECT * FROM ticket WHERE id = %s
assert row["status"] == "PENDING"
assert row["requester_id"] == me["id"]   # 报单人不能是别人
assert row["version"] == 0
```

更有价值的是**反向断言**——不该写的必须证明没写：

```python
# 标题超长被 400 拒了，那就不能留半条脏数据
assert count_tickets_by_title(db, title) == 0
```

库连不上时这些用例直接 `skip` 并说明原因，不会用接口结果假装验过库。

---

## 6. 本地起被测环境（无 Docker 时的最省事做法）

```powershell
# MySQL 便携版，跑在 3307，不装服务、不动注册表
mysqld --initialize-insecure --datadir=D:\env\mysql8\data
mysqld --datadir=D:\env\mysql8\data --port=3307 --innodb-buffer-pool-size=64M
mysql -h 127.0.0.1 -P 3307 -u root -e "CREATE DATABASE workorder CHARACTER SET utf8mb4;"

# 后端：Flyway 启动时自动建表 + 灌种子数据
cd workorder-platform\backend
$env:DB_URL="jdbc:mysql://127.0.0.1:3307/workorder?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC&characterEncoding=UTF-8"
$env:DB_USERNAME="kit"; $env:DB_PASSWORD="kit1234"
mvn spring-boot:run
```

有 Docker 的话一条命令：`docker compose -f workorder-platform/infra/docker-compose.yml up -d`，然后把 `.env` 的库地址改到 3306。

---

## 7. 每晚的流水线

`.github/workflows/api-nightly.yml`：

1. 起 MySQL 8.4 service 容器；
2. 拉被测项目 `workorder-platform` 并 `mvnw package`，用 CI 的库把它跑起来（不是打线上环境——线上没有库，落库断言会全跳过）；
3. 跑 40 条用例；
4. 生成 Allure 报告，artifact 留 14 天，同时发到 `gh-pages`。

失败不影响报告生成，报告比日志更先被打开。

CI 实跑结果：`Initialize containers → 装 JDK → clone + package 被测项目 → 起服务 → 装 Python → pytest → Allure → upload-artifact → gh-pages` 全链路跑通。修复前 pytest 以 exit 1 结束（**4 failed / 36 passed**，红的正是下面那 3 个真实缺陷，换干净 runner 照样复现）；被测项目修好之后同一套用例 **40 passed**，nightly 转绿。

- 在线报告（每次运行覆盖）：https://123chenyunzhu.github.io/api-test-kit/
- 运行记录：https://github.com/123chenyunzhu/api-test-kit/actions

> `ci/api-nightly.yml` 是同一份工作流的镜像，只为在推送 token 缺 `workflow` scope 时留个可复制的副本，不参与执行——真正生效的只有 `.github/workflows/api-nightly.yml`。

---

## 7.1 这套件跑出的缺陷

三条都是真跑出来的，修复都在被测项目里，用例一行没改，详见 [`docs/defect-report.md`](docs/defect-report.md)：

| 编号 | 一句话 | 严重级 | 卡住的用例 | 修复提交 |
|---|---|---|---|---|
| DEF-001 | 关键字搜索里 `%`/`_` 被当通配符，`keyword=%` 返回全表 | 严重 | `test_keyword_percent_is_literal` | `92d8ad1` |
| DEF-002 | 建单无幂等，同一请求体两次落两行；`Idempotency-Key` 不被识别 | 严重 | `test_duplicate_submit_creates_single_ticket`、`test_idempotency_key_prevents_duplicate` | `92d8ad1` |
| DEF-003 | 账号停用后旧 JWT 仍可访问业务接口 | 高 | `test_disabled_account_token_rejected` | `510e6da` |

---

## 8. 已知限制

- **托管环境跑不了全量**：线上只有应用没有库，`db` fixture 会把 12 条落库断言 skip 掉；要跑全量必须自建环境。
- **过期票用例需要 `JWT_SECRET`**：只有本地/CI 的测试库才配这个变量，线上不配，用例自动跳过。
- **不覆盖性能与安全扫描**：并发只验证乐观锁语义（两个请求恰好一个成功），不做压测；注入只验 LIKE 通配符这一处。
- 造的数据默认清理（`KIT_CLEANUP=1`），托管环境请设 0。
