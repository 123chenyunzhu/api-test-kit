"""状态机：谁能推、推到哪、重复推会怎样、并发推会发生什么。"""

from concurrent.futures import ThreadPoolExecutor

import allure
import pytest

from kit.db import activities_of, ticket_row

pytestmark = [pytest.mark.state]


def _claim(agent, ticket_id: int):
    return agent.post(f"/api/tickets/{ticket_id}/transitions", json={"targetStatus": "IN_PROGRESS"})


def _resolve(agent, ticket_id: int, resolution: str = "已重启服务并观察 10 分钟"):
    return agent.post(
        f"/api/tickets/{ticket_id}/transitions",
        json={"targetStatus": "RESOLVED", "resolution": resolution},
    )


def _confirm(emp, ticket_id: int):
    return emp.post(
        f"/api/tickets/{ticket_id}/transitions",
        json={"targetStatus": "CLOSED", "note": "验收通过"},
    )


@allure.feature("状态流转")
class TestTicketState:

    @allure.story("受理")
    @allure.title("处理人认领待受理单：进入处理中，处理人与版本同步落库")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_agent_claims_pending_ticket(self, create_ticket, agent1, db):
        ticket = create_ticket(case="认领")["summary"]
        agent_id = agent1.get("/api/auth/me").json()["data"]["id"]

        resp = _claim(agent1, ticket["id"])

        assert resp.status_code == 200, resp.text
        detail = resp.json()["data"]
        assert detail["summary"]["status"] == "IN_PROGRESS"
        assert detail["summary"]["assigneeId"] == agent_id
        row = ticket_row(db, ticket["id"])
        assert row["status"] == "IN_PROGRESS"
        assert row["assignee_id"] == agent_id
        assert row["version"] == 1, f"版本应随一次流转 +1，实际 {row['version']}"

    @allure.story("受理")
    @allure.title("重复认领同一张单：第二次必须是 409，不能静默成功")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_claim_twice_conflicts(self, create_ticket, agent1, db):
        ticket = create_ticket(case="重复认领")["summary"]
        assert _claim(agent1, ticket["id"]).status_code == 200

        again = _claim(agent1, ticket["id"])

        assert again.status_code == 409, again.text
        assert again.json()["code"] == 40901
        assert ticket_row(db, ticket["id"])["version"] == 1, "重复请求把版本又推了一次"

    @allure.story("结论")
    @allure.title("不填处理结论就置为待确认：拒绝 422，状态与结论都不变")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_resolve_without_resolution_rejected(self, create_ticket, agent1, db):
        ticket = create_ticket(case="空结论")["summary"]
        _claim(agent1, ticket["id"])

        resp = agent1.post(
            f"/api/tickets/{ticket['id']}/transitions",
            json={"targetStatus": "RESOLVED"},
        )

        assert resp.status_code == 422, resp.text
        assert resp.json()["code"] == 42200
        row = ticket_row(db, ticket["id"])
        assert row["status"] == "IN_PROGRESS"
        assert row["resolution"] is None

    @allure.story("验收")
    @allure.title("已关闭的单再验收：409，且不产生重复的关闭时间线")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_confirm_twice_conflicts(self, create_ticket, agent1, emp1, db):
        ticket = create_ticket(case="重复验收")["summary"]
        _claim(agent1, ticket["id"])
        _resolve(agent1, ticket["id"])
        assert _confirm(emp1, ticket["id"]).status_code == 200

        again = _confirm(emp1, ticket["id"])

        assert again.status_code == 409, again.text
        row = ticket_row(db, ticket["id"])
        assert row["status"] == "CLOSED"
        closed_events = [a for a in activities_of(db, ticket["id"]) if a["to_status"] == "CLOSED"]
        assert len(closed_events) == 1, f"重复验收留下了 {len(closed_events)} 条关闭记录"

    @allure.story("权限")
    @allure.title("处理人不能动别人名下的单：403")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_other_agent_cannot_resolve(self, create_ticket, agent1, agent2, db):
        ticket = create_ticket(case="越权处理")["summary"]
        _claim(agent1, ticket["id"])

        resp = _resolve(agent2, ticket["id"])

        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == 40300
        assert ticket_row(db, ticket["id"])["status"] == "IN_PROGRESS"

    @allure.story("终态")
    @allure.title("已取消的单不能再流转：409，closed_at 保留")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_cancelled_ticket_is_terminal(self, create_ticket, emp1, db):
        ticket = create_ticket(case="取消后重开")["summary"]
        cancel = emp1.post(
            f"/api/tickets/{ticket['id']}/transitions",
            json={"targetStatus": "CANCELLED", "note": "重复提单"},
        )
        assert cancel.status_code == 200, cancel.text

        resp = emp1.post(
            f"/api/tickets/{ticket['id']}/transitions",
            json={"targetStatus": "IN_PROGRESS"},
        )

        assert resp.status_code == 409, resp.text
        assert resp.json()["code"] == 40901
        row = ticket_row(db, ticket["id"])
        assert row["status"] == "CANCELLED"
        assert row["closed_at"] is not None, "取消后 closed_at 为空，时间线不完整"

    @allure.story("评论")
    @allure.title("追加评论：时间线写入原文，版本与更新时间同步推进")
    @allure.severity(allure.severity_level.NORMAL)
    def test_comment_persists_and_bumps_version(self, create_ticket, emp1, db):
        ticket = create_ticket(case="评论落库")["summary"]
        note = "补充：重启过一次打印服务，仍未恢复"

        resp = emp1.post(f"/api/tickets/{ticket['id']}/comments", json={"note": note})

        assert resp.status_code == 200, resp.text
        rows = activities_of(db, ticket["id"])
        comments = [a for a in rows if a["type"] == "COMMENTED"]
        assert len(comments) == 1
        assert comments[0]["note"] == note
        assert comments[0]["operator_id"] == ticket["requesterId"]
        row = ticket_row(db, ticket["id"])
        assert row["version"] == 1, "评论没有推进乐观锁版本，后续并发判断会失效"
        assert row["updated_at"] >= row["created_at"]

    @allure.story("并发")
    @allure.title("两个请求同时验收同一张单：恰好一个成功，一个 409")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_concurrent_confirm_only_one_wins(self, create_ticket, agent1, emp1, tokens, cfg, db):
        ticket = create_ticket(case="并发验收")["summary"]
        _claim(agent1, ticket["id"])
        _resolve(agent1, ticket["id"])

        from kit.client import ApiClient

        def fire() -> int:
            client = ApiClient(cfg.base_url, cfg.request_timeout, tokens["employee1"])
            try:
                return _confirm(client, ticket["id"]).status_code
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(pool.map(lambda _: fire(), range(2)))

        assert statuses == [200, 409], f"乐观锁没兜住并发：两个请求的状态码是 {statuses}"
        assert ticket_row(db, ticket["id"])["status"] == "CLOSED"
        closed_events = [a for a in activities_of(db, ticket["id"]) if a["to_status"] == "CLOSED"]
        assert len(closed_events) == 1, "并发下关闭事件写了两条"
