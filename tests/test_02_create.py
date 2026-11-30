"""建单：正向字段、边界长度、参数校验，以及「没写进去的也要证明没写进去」。"""

import allure
import pytest

from kit.db import count_tickets_by_title, ticket_row
from kit.data import title_for

pytestmark = [pytest.mark.create]


@allure.feature("建单")
class TestCreateTicket:

    @allure.story("正向")
    @allure.title("建单成功：状态待受理、单号合规、版本从 0 开始")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_create_ticket_returns_pending(self, create_ticket):
        detail = create_ticket(case="正向建单")
        summary = detail["summary"]

        assert summary["status"] == "PENDING"
        assert summary["statusLabel"] == "待受理"
        assert summary["ticketNo"].startswith("WO-") and len(summary["ticketNo"].split("-")) == 3
        assert detail["version"] == 0
        assert "CANCELLED" in detail["allowedActions"], "报单人在待受理状态下应能撤销"

    @allure.story("落库")
    @allure.title("建单后数据库字段与响应一致（标题/描述/枚举/归属/单号）")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_create_ticket_persists_fields(self, create_ticket, db, emp1):
        detail = create_ticket(case="落库校验", priority="HIGH", category="NETWORK")
        ticket_id = detail["summary"]["id"]
        me = emp1.get("/api/auth/me").json()["data"]

        row = ticket_row(db, ticket_id)

        assert row is not None, "接口返回成功但库里没有这张单"
        assert row["ticket_no"] == detail["summary"]["ticketNo"]
        assert row["status"] == "PENDING"
        assert row["priority"] == "HIGH"
        assert row["category"] == "NETWORK"
        assert row["requester_id"] == me["id"], "报单人落库不是当前登录人"
        assert row["customer_id"] == detail["summary"]["customerId"]
        assert row["version"] == 0
        assert row["created_at"] is not None and row["updated_at"] is not None
        assert row["assignee_id"] is None

    @allure.story("落库")
    @allure.title("建单同时写一条 CREATED 时间线，from_status 为空")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_create_ticket_writes_created_activity(self, create_ticket, db):
        detail = create_ticket(case="时间线校验")

        from kit.db import activities_of

        rows = activities_of(db, detail["summary"]["id"])

        assert len(rows) >= 1
        first = rows[0]
        assert first["type"] == "CREATED"
        assert first["from_status"] is None
        assert first["to_status"] == "PENDING"
        assert first["operator_id"] == detail["summary"]["requesterId"]

    @allure.story("边界")
    @allure.title("标题正好 120 字：允许，且完整落库")
    @allure.severity(allure.severity_level.NORMAL)
    def test_title_at_max_length_accepted(self, emp1, customer_id, created_ids, db):
        title = "长" * 120
        payload = {
            "title": title,
            "description": "边界内标题",
            "priority": "LOW",
            "category": "OTHER",
            "customerId": customer_id,
        }

        resp = emp1.post("/api/tickets", json=payload)

        assert resp.status_code == 200, resp.text
        ticket_id = resp.json()["data"]["summary"]["id"]
        created_ids.append(ticket_id)
        assert ticket_row(db, ticket_id)["title"] == title

    @allure.story("边界")
    @allure.title("标题 121 字：拒绝 400，且库里不留半条数据")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_title_over_max_length_rejected(self, emp1, customer_id, db):
        title = "长" * 121
        payload = {
            "title": title,
            "description": "超出标题上限",
            "priority": "LOW",
            "category": "OTHER",
            "customerId": customer_id,
        }

        resp = emp1.post("/api/tickets", json=payload)

        assert resp.status_code == 400
        assert resp.json()["code"] == 40000
        assert "title" in str(resp.json()["data"])
        assert count_tickets_by_title(db, title) == 0, "校验失败却写进了库"

    @allure.story("边界")
    @allure.title("描述 4001 字：拒绝 400（上限 4000）")
    @allure.severity(allure.severity_level.NORMAL)
    def test_description_over_max_length_rejected(self, emp1, customer_id, run_id):
        payload = {
            "title": title_for(run_id, "超长描述"),
            "description": "描" * 4001,
            "priority": "LOW",
            "category": "OTHER",
            "customerId": customer_id,
        }

        resp = emp1.post("/api/tickets", json=payload)

        assert resp.status_code == 400
        assert "description" in str(resp.json()["data"])

    @allure.story("边界")
    @allure.title("标题为纯空白：拒绝 400（不能 trim 之后当空串落库）")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_blank_title_rejected(self, emp1, customer_id):
        payload = {
            "title": "   ",
            "description": "空白标题",
            "priority": "LOW",
            "category": "OTHER",
            "customerId": customer_id,
        }

        resp = emp1.post("/api/tickets", json=payload)

        assert resp.status_code == 400
        assert resp.json()["code"] == 40000

    @allure.story("边界")
    @allure.title("优先级取值不在枚举内：拒绝 400")
    @allure.severity(allure.severity_level.NORMAL)
    def test_invalid_priority_rejected(self, emp1, customer_id, run_id):
        payload = {
            "title": title_for(run_id, "非法优先级"),
            "description": "priority=SUPER",
            "priority": "SUPER",
            "category": "OTHER",
            "customerId": customer_id,
        }

        resp = emp1.post("/api/tickets", json=payload)

        assert resp.status_code == 400
        assert "priority" in str(resp.json()["data"])

    @allure.story("业务规则")
    @allure.title("客户已停用时建单：拒绝 422，且不落库")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_disabled_customer_rejected(self, admin, emp1, run_id, created_customer_ids, db):
        name = f"停用客户-{run_id}"
        created = admin.post("/api/customers", json={"name": name, "contactName": "测试"})
        assert created.status_code == 200, created.text
        customer_id = created.json()["data"]["id"]
        created_customer_ids.append(customer_id)
        disabled = admin.put(f"/api/customers/{customer_id}", json={"name": name, "enabled": False})
        assert disabled.status_code == 200, disabled.text

        title = title_for(run_id, "停用客户建单")
        resp = emp1.post(
            "/api/tickets",
            json={
                "title": title,
                "description": "向停用客户建单",
                "priority": "LOW",
                "category": "OTHER",
                "customerId": customer_id,
            },
        )

        assert resp.status_code == 422, resp.text
        assert resp.json()["code"] == 42200
        assert count_tickets_by_title(db, title) == 0, "客户已停用，工单却落了库"
