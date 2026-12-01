# 缺陷报告 · workorder-platform

| 项 | 值 |
|---|---|
| 被测系统 | workorder-platform（工单与客户管理后台） |
| 被测版本 | `b8351c5`（main） |
| 运行环境 | JDK 21 · Spring Boot 3.5 · MySQL 8.4.5（本地）· 前端未参与，全部走 HTTP |
| 测试工具 | pytest 9.2.0 · requests 2.34.2 · PyMySQL 1.2.4 · Allure 2.30 |
| 执行日期 | 2026-11-30 |
| 范围 | 40 条接口用例（正向 9 / 边界 12 / 鉴权 9 / 分页 4 / 幂等与导出 6），12 条带 SQL 落库断言 |
| 结果 | 36 通过 · 4 失败 · 0 跳过，失败收敛为 3 个缺陷 |
| 修复后复测 | **40 通过 · 0 失败**（2026-12-01，被测项目 commit `92d8ad1` + `510e6da`） |

## 结论

| ID | 标题 | 严重级 | 类型 | 状态 |
|---|---|---|---|---|
| DEF-001 | 关键词筛选把 `%`/`_` 当通配符，搜符号等于搜全表 | 中 | 功能 / 输入处理 | 已修复 `92d8ad1` |
| DEF-002 | 建单接口没有幂等约束，同一请求提交两次落两张单 | 中 | 功能 / 数据一致性 | 已修复 `92d8ad1` |
| DEF-003 | 账号停用后已签发的 token 仍可继续访问业务接口 | 中高 | 安全 / 鉴权 | 已修复 `510e6da` |

> 三个缺陷都已按下面的「修复建议」落地，改完重跑同一套用例：40 条全绿。改的是被测项目（`workorder-platform`），用例一行没动——这是这条链路上最有说服力的一步：用例既能抓出缺陷，也能证明缺陷真的修好了。

---

## DEF-001 关键词筛选把 `%` / `_` 当通配符

**严重级**：中　**类型**：功能缺陷（输入未转义）　**用例**：`test_keyword_percent_is_literal`

### 复现步骤

1. 用 `employee1` 登录，确认自己可见的工单总数：

   ```
   GET /api/tickets?size=100
   → data.total = 18
   ```

2. 关键词只传一个百分号：

   ```
   GET /api/tickets?keyword=%25&size=100
   ```

### 期望

只返回标题、单号或描述里**真的含有 `%`** 的工单。本次库里只有 1 条标题带 `%`（`[AT-xxx] 折扣100%的服务器`），应返回 `total = 1`。

### 实际

`total = 18`，即该账号可见的**全部**工单都被命中。用例断言 `assert 18 == 1` 失败。

同理 `keyword=_` 会变成「任意单字符」匹配，`keyword=a_b` 会命中 `axb`。这不是单纯的搜不准：它让筛选条件可以被一个字符绕过，配合分页能扫出本不该被筛出来的数据面。

### 根因

`ticket/TicketFilter.java` 的 `toWrapper()`：

```java
wrapper.and(w -> w.like(Ticket::getTitle, keywordValue)
        .or().like(Ticket::getTicketNo, keywordValue)
        .or().like(Ticket::getDescription, keywordValue));
```

MyBatis-Plus 的 `like` 直接拼 `LIKE CONCAT('%', ?, '%')`，不转义用户输入里的 `%`、`_`、`\`。同样的写法还出现在 `CustomerService.list()` 与 `UserService.list()`。

### 修复建议

在进入 wrapper 之前统一转义，并显式声明转义符（三处共用一个小工具，别各写各的）：

```java
static String escapeLike(String raw) {
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_");
}
// SQL: title LIKE CONCAT('%', #{kw}, '%') ESCAPE '\\'
```

或改用 `apply("(title LIKE {0} ESCAPE '\\\\' OR ...)", "%" + escapeLike(kw) + "%")`。

### 修复落地（`92d8ad1`）

新增 `common/LikePattern`，`\` / `%` / `_` 先转义再进 wrapper；工单、客户、用户三处筛选共用这一个口径，不再各写一遍：

```java
keywordValue = StringUtils.hasText(keyword) ? LikePattern.literal(keyword.trim()) : null;
```

复测：`keyword=%` 从命中全表变为命中 1 条（库里唯一带 `%` 的标题）。

### 验证方式

```powershell
python -m pytest tests/test_03_query.py -k percent
```

---

## DEF-002 建单接口没有幂等约束

**严重级**：中　**类型**：功能缺陷（数据一致性）　**用例**：`test_duplicate_submit_creates_single_ticket`、`test_idempotency_key_prevents_duplicate`

### 复现步骤

1. `employee1` 登录拿 token。
2. 用**完全相同的请求体**连续提交两次（模拟前端双击、网关重试、用户狂点）：

   ```bash
   curl -X POST http://127.0.0.1:8080/api/tickets \
     -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
     -d '{"title":"[AT-xxx] 重复提交","description":"同一份请求体","priority":"MEDIUM","category":"SOFTWARE","customerId":1}'
   # 连发两次，另一次带上相同 Idempotency-Key
   ```

3. 直接查库：

   ```sql
   SELECT id, ticket_no FROM ticket WHERE title = '[AT-xxx] 重复提交';
   ```

### 期望

一张单。第二次请求应返回已有单据（200 + 同一 id），或明确拒绝（409）。

### 实际

两次都返回 `HTTP 200 / code 0`，库里是两行：

```
id=10004  no=WO-20261130-0004
id=10005  no=WO-20261130-0005
```

带 `Idempotency-Key` 的重试同样落两张——服务端根本不读这个头。两条用例分别在 `assert 2 == 1` 处失败。

### 影响

一线坐席双击提交就产生两张重复工单，随后两张单各自被受理、各自被处理，客户收到两次回访；重复单还会稀释工单量与工单处理时长的统计口径。工单系统里这属于典型脏数据源。

### 根因

`ticket/TicketService.java#submit()` 直接 `ticketMapper.insert(ticket)`，没有任何去重依据：表上只有 `uk_ticket_no`（单号自增后生成，天然不同），没有业务键唯一约束，也没有读 `Idempotency-Key`。

### 修复建议

1. 前端在打开建单弹窗时生成 `clientRequestId`（UUID），随请求一起提交；
2. 服务端把 `Idempotency-Key` 落到 `ticket.client_request_id`，加唯一索引 `uk_ticket_requester_request (requester_id, client_request_id)`；
3. 捕获 `DuplicateKeyException`，查出已有单原样返回；
4. 没有幂等键时，退一步做 60 秒窗口去重（同 `requester_id + title + description`），至少挡住连点。

### 修复落地（`92d8ad1`）

- `V3__ticket_idempotency.sql`：`ticket.client_request_id` + 唯一索引 `(requester_id, client_request_id)`，NULL 允许多行，老客户端不受影响；
- 建单接口读 `Idempotency-Key`，撞键时把已有单据原样返回（200 + 同一 id）；
- 没带键的老客户端退一步：60 秒窗口内「同报单人 + 同标题 + 同描述」视为重放；
- 并发下两个请求都过了查重时，唯一索引只放行一个，另一个捕获 `DuplicateKeyException` 后返回赢家。

复测：两条用例都从「库里 2 行」变为 1 行，第二次请求返回同一张单的详情。

### 验证方式

```powershell
python -m pytest tests/test_05_idempotency_export.py -k duplicate
```

---

## DEF-003 账号停用后旧 token 仍可访问

**严重级**：中高　**类型**：安全缺陷（鉴权）　**用例**：`test_disabled_account_token_rejected`

### 复现步骤

1. 管理员建一个临时 AGENT 账号并登录，确认能访问：

   ```
   POST /api/users          {"username":"at-xxxx","password":"Temp@12345","displayName":"临时账号","role":"AGENT"}
   POST /api/auth/login     → token
   GET  /api/tickets        → 200
   ```

2. 管理员停用该账号：

   ```
   PUT /api/users/{id}      {"enabled": false} → 200
   ```

3. 用**停用前签发的那个 token** 再访问：

   ```
   GET /api/tickets   Authorization: Bearer <旧 token>
   ```

### 期望

`401 / 40100`。账号已经停用，凭据应当立即失效。

### 实际

`HTTP 200`，token 照常访问列表、详情、建单、流转。用例在 `assert 200 == 401` 处失败。

### 影响

停用操作在 8 小时（`app.jwt.ttl=PT8H`）内等于没做：离职人员、被盗账号、被临时封禁的账号仍可正常提单与处理工单。管理员看到「已停用」的界面状态，与系统真实放行状态不一致——这是审计上最难受的一类不一致。

### 根因

`auth/JwtAuthenticationFilter.java` 只做验签，把 token 里的 `id/role` 直接放进 `SecurityContext`；`AuthService.login()` 里的 `enabled` 判断只在登录那一刻生效。停用、改密、降权都不会让已发出的 token 失效。

### 修复建议

按代价从低到高，任选其一：

1. `sys_user` 加 `token_version`，签发时写进 claim，每次请求比对（一次主键查询，可加 60 秒本地缓存）；
2. 过滤器里对 `enabled=false` 直接拒绝（同样一次查询，最直观）；
3. Redis 维护 jti 黑名单 + 停用时写入，适合多实例；
4. 短期兜底：把 `app.jwt.ttl` 压到 30 分钟并配 refresh token。

### 修复落地（`510e6da`）

`JwtAuthenticationFilter` 验签之后再回查一次账号状态，`enabled=false` 或账号已不存在时不建立登录态，落到匿名由 entry point 回 401：

```java
private boolean isActive(AuthUser user) {
    User current = userMapper.selectById(user.id());
    return current != null && Boolean.TRUE.equals(current.getEnabled());
}
```

代价是每个已认证请求多一次主键查询；换来的是停用、删号对旧 token 立刻生效。单测补了一条回归：停用账号的 token 不会建立登录态。

### 验证方式

```powershell
python -m pytest tests/test_01_auth.py -k disabled
```

---

## 其他已复现、未计入前三条的观察

这三条都是真跑出来的，只是触发门槛或影响面比上面三条低，列在这里备查。

| # | 现象 | 严重级 | 证据 | 位置 |
|---|---|---|---|---|
| 1 | 单号用 `id % 10000` 生成，同一日期内 id 相差 10000 的两张单拿到同一单号，第二次建单直接 500 | 中（触发门槛高：单日破万单） | `HTTP 500 / code=50000`，两张单都是 `WO-20261130-0001` | `TicketService#submit()` |
| 2 | 已取消/已关闭的工单仍可追加评论，且会推进 `version` 与 `updated_at` | 低 | 取消后 `POST /comments` → 200，`version 1→2` | `TicketService#comment()` 无终态校验 |
| 3 | 把同一张单重复指派给同一处理人，时间线记 2 条 ASSIGNED | 低 | `SELECT COUNT(*) ... type='ASSIGNED'` → 2 | `TicketService#assign()` 无「人没变就不写」判断 |

复现脚本：`python exploratory/probe_findings.py`（会打印每一步的前提与实际结果，结束时清理自己造的数据）。

---

## 测试侧的两处自我修正

写用例时踩到的坑，记下来避免下次误报：

1. **篡改签名的用例一开始是假通过**：改的是 base64 签名末位，而 32 字节签名的末字符只有 2 位有效，改动可能解出同一串字节。改成改中间一位后才真正验到「签名校验生效」。
2. **分页用例的算术错误**：12 张单按每页 5 条只该取到 5+5+2=12 条，第一版断言写了 15，是用例错、不是服务错。失败先怀疑自己，再怀疑被测系统。
