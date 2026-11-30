"""探索性验证脚本（不属于 40 条基线）。

基线用例回答「按约定该怎样」，这个脚本回答「我怀疑这里有问题，能不能坐实」。
每条探测都打印：注入什么前提、实际看到了什么。结论写进 docs/defect-report.md。

用法：python exploratory/probe_findings.py
前提：API 与数据库都能连（读 .env）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kit.client import ApiClient
from kit.config import settings
from kit.data import new_run_id, ticket_payload
from kit.db import Db, activities_of, ticket_row


def hr(title: str) -> None:
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def main() -> int:
    run_id = new_run_id()
    api = ApiClient(settings.base_url, settings.request_timeout)
    api.wait_healthy(settings.health_timeout)
    db = Db.connect(settings)

    tokens = {
        role: api.post("/api/auth/login", json={"username": u, "password": p}).json()["data"]["token"]
        for role, (u, p) in settings.accounts.items()
    }
    admin = api.with_token(tokens["admin"])
    emp = api.with_token(tokens["employee1"])
    agent = api.with_token(tokens["agent1"])
    customer_id = emp.get("/api/customers", params={"enabled": "true"}).json()["data"][0]["id"]
    created: list[int] = []

    # ---------------------------------------------------------------- 探测 1
    hr("探测 1：单号生成是否会撞唯一键（id % 10000）")
    max_id = int(db.scalar("SELECT IFNULL(MAX(id), 0) FROM ticket") or 0)
    try:
        db.execute("ALTER TABLE ticket AUTO_INCREMENT = 10001")
        first = emp.post("/api/tickets", json=ticket_payload(run_id, "单号探测-A", customer_id))
        print(f"第 1 次建单：HTTP {first.status_code}  单号={first.json().get('data', {}).get('summary', {}).get('ticketNo')}")
        if first.status_code == 200:
            created.append(first.json()["data"]["summary"]["id"])

        db.execute("ALTER TABLE ticket AUTO_INCREMENT = 20001")
        second = emp.post("/api/tickets", json=ticket_payload(run_id, "单号探测-B", customer_id))
        body = second.json()
        print(f"第 2 次建单：HTTP {second.status_code}  code={body.get('code')}  message={body.get('message')}")
        if second.status_code == 200:
            created.append(body["data"]["summary"]["id"])
        else:
            print("→ 同一日期内 id 相距 10000 的两张单拿到同一个单号，被 uk_ticket_no 拒绝（500）")
    finally:
        db.execute("ALTER TABLE ticket AUTO_INCREMENT = %s", (max_id + 1,))

    # ---------------------------------------------------------------- 探测 2
    hr("探测 2：已关闭的工单还能不能追加评论")
    payload = ticket_payload(run_id, "关闭后评论", customer_id)
    ticket = emp.post("/api/tickets", json=payload).json()["data"]["summary"]
    created.append(ticket["id"])
    emp.post(f"/api/tickets/{ticket['id']}/transitions", json={"targetStatus": "CANCELLED", "note": "取消"})
    after_cancel = ticket_row(db, ticket["id"])
    comment = emp.post(f"/api/tickets/{ticket['id']}/comments", json={"note": "这张单已经取消了，我还能评论"})
    after_comment = ticket_row(db, ticket["id"])
    print(f"取消后状态={after_cancel['status']}  closed_at={after_cancel['closed_at']}")
    print(f"对已取消单追加评论：HTTP {comment.status_code}  code={comment.json().get('code')}")
    print(f"评论后：status={after_comment['status']}  version={after_comment['version']}  updated_at={after_comment['updated_at']}")

    # ---------------------------------------------------------------- 探测 3
    hr("探测 3：同一处理人被重复指派，时间线是否重复记账")
    payload = ticket_payload(run_id, "重复指派", customer_id)
    t3 = emp.post("/api/tickets", json=payload).json()["data"]["summary"]
    created.append(t3["id"])
    agent_id = agent.get("/api/auth/me").json()["data"]["id"]
    admin.post(f"/api/tickets/{t3['id']}/assign", json={"assigneeId": agent_id})
    admin.post(f"/api/tickets/{t3['id']}/assign", json={"assigneeId": agent_id})
    assigned = [a for a in activities_of(db, t3["id"]) if a["type"] == "ASSIGNED"]
    print(f"ASSIGNED 时间线条数={len(assigned)}（期望 1）")

    # ---------------------------------------------------------------- 探测 4
    hr("探测 4：同一请求体连发两次，库里会有几张单")
    payload = ticket_payload(run_id, "双击提交", customer_id)
    r1 = emp.post("/api/tickets", json=payload)
    r2 = emp.post("/api/tickets", json=payload)
    rows = db.all("SELECT id, ticket_no, title FROM ticket WHERE title = %s", (payload["title"],))
    created.extend(row["id"] for row in rows)
    print(f"两次响应 HTTP={r1.status_code}/{r2.status_code}，库里行数={len(rows)}")
    for row in rows:
        print(f"  id={row['id']} no={row['ticket_no']}")

    # ---------------------------------------------------------------- 收尾
    if created:
        marks = ",".join(["%s"] * len(created))
        db.execute(f"DELETE FROM ticket_activity WHERE ticket_id IN ({marks})", tuple(created))
        db.execute(f"DELETE FROM ticket WHERE id IN ({marks})", tuple(created))
        print(f"\n已清理探测数据：{len(created)} 张单")
    db.close()
    api.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
