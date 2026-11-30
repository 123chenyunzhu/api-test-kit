"""列表与分页：边界值、翻页一致性、数据边界、筛选语义。"""

import allure
import pytest

from kit.db import count_tickets_by_requester
from kit.data import title_for

pytestmark = [pytest.mark.query]


@allure.feature("查询与分页")
class TestTicketQuery:

    @allure.story("分页")
    @allure.title("不带参数：默认第 1 页、每页 10 条")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_default_paging(self, emp1):
        resp = emp1.get("/api/tickets")

        assert resp.status_code == 200
        page = resp.json()["data"]
        assert page["page"] == 1
        assert page["size"] == 10
        assert len(page["records"]) <= 10
        assert page["total"] >= 0

    @allure.story("分页")
    @allure.title("size=100：上限内允许")
    @allure.severity(allure.severity_level.NORMAL)
    def test_size_upper_bound_accepted(self, emp1):
        resp = emp1.get("/api/tickets", params={"page": 1, "size": 100})

        assert resp.status_code == 200
        page = resp.json()["data"]
        assert page["size"] == 100
        assert len(page["records"]) <= 100

    @allure.story("分页")
    @allure.title("size=101：越过上限拒绝 400")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_size_over_upper_bound_rejected(self, emp1):
        resp = emp1.get("/api/tickets", params={"page": 1, "size": 101})

        assert resp.status_code == 400
        assert resp.json()["code"] == 40000

    @allure.story("分页")
    @allure.title("page=0：拒绝 400（页码从 1 开始）")
    @allure.severity(allure.severity_level.NORMAL)
    def test_page_zero_rejected(self, emp1):
        resp = emp1.get("/api/tickets", params={"page": 0, "size": 10})

        assert resp.status_code == 400
        assert resp.json()["code"] == 40000

    @allure.story("分页")
    @allure.title("逐页取回不重不漏，total 在各页保持一致")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_pages_are_disjoint_and_total_stable(self, emp1, pagination_seed):
        keyword = pagination_seed["keyword"]
        seen: list[int] = []
        totals: set[int] = set()

        for page_no in (1, 2, 3):
            resp = emp1.get("/api/tickets", params={"keyword": keyword, "page": page_no, "size": 5})
            assert resp.status_code == 200, resp.text
            body = resp.json()["data"]
            totals.add(body["total"])
            seen.extend(record["id"] for record in body["records"])

        assert len(seen) == 12, f"三页共取到 {len(seen)} 条，应为 5+5+2（总共造了 12 张）"
        assert len(set(seen)) == len(seen), "同一张单在多页重复出现"
        assert totals == {12}, f"各页 total 不一致或与造数数量不符：{totals}"

    @allure.story("数据边界")
    @allure.title("EMPLOYEE 只能查到自己报的单，别人的一条都看不到")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_employee_only_sees_own_tickets(self, emp1, emp2, pagination_seed, db):
        keyword = pagination_seed["keyword"]

        mine = emp1.get("/api/tickets", params={"keyword": keyword, "size": 100}).json()["data"]
        others = emp2.get("/api/tickets", params={"keyword": keyword, "size": 100}).json()["data"]

        assert mine["total"] >= 12
        assert others["total"] == 0, "EMPLOYEE 看到了别人报的工单"
        assert others["records"] == []
        me = emp1.get("/api/auth/me").json()["data"]
        assert count_tickets_by_requester(db, me["id"]) >= mine["total"]

    @allure.story("筛选")
    @allure.title("sortBy 不在白名单内：拒绝 400，不做静默兜底")
    @allure.severity(allure.severity_level.NORMAL)
    def test_sort_by_whitelist_enforced(self, emp1):
        resp = emp1.get("/api/tickets", params={"sortBy": "id"})

        assert resp.status_code == 400
        assert resp.json()["code"] == 40000

    @allure.story("筛选")
    @allure.title("关键词里的 % 必须当字面量，不能变成通配符")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_keyword_percent_is_literal(self, emp1, created_ids, customer_id, run_id):
        title = title_for(run_id, "折扣100%的服务器")
        created = emp1.post(
            "/api/tickets",
            json={
                "title": title,
                "description": "标题里带百分号",
                "priority": "LOW",
                "category": "OTHER",
                "customerId": customer_id,
            },
        )
        assert created.status_code == 200, created.text
        created_ids.append(created.json()["data"]["summary"]["id"])

        resp = emp1.get("/api/tickets", params={"keyword": "%", "size": 100})

        assert resp.status_code == 200
        body = resp.json()["data"]
        assert body["total"] == 1, (
            f"搜索 '%' 命中了 {body['total']} 条：LIKE 通配符没有被转义，用户搜符号等于搜全表"
        )
