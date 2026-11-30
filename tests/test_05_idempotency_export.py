"""幂等与导出。

幂等这一组考的是「同一个意图重复到达会怎样」：双击提交、网关重试、消息重投。
导出考的是「文件里的行数必须等于筛选命中的行数」——少一行比报错更难被发现。
"""

import uuid
from io import BytesIO

import allure
import pytest
from openpyxl import load_workbook

from kit.db import count_tickets_by_title
from kit.data import ticket_payload, title_for

pytestmark = [pytest.mark.idempotency]


def _rows_of(content: bytes) -> list[tuple]:
    workbook = load_workbook(BytesIO(content), read_only=True)
    try:
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()
    return rows[1:] if rows else []


@allure.feature("幂等")
class TestIdempotency:

    @allure.story("重复提交")
    @allure.title("同一份建单请求连发两次：库里只能有一张单")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_duplicate_submit_creates_single_ticket(self, emp1, run_id, customer_id, created_ids, db):
        payload = ticket_payload(run_id, "重复提交", customer_id)

        first = emp1.post("/api/tickets", json=payload)
        second = emp1.post("/api/tickets", json=payload)

        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        created_ids.extend([first.json()["data"]["summary"]["id"], second.json()["data"]["summary"]["id"]])

        assert count_tickets_by_title(db, payload["title"]) == 1, (
            "同一个请求体提交两次写了两张单：双击或网关重试就会产生重复工单"
        )

    @allure.story("重复提交")
    @allure.title("带同一个 Idempotency-Key 重试：库里只能有一张单")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_idempotency_key_prevents_duplicate(self, emp1, run_id, customer_id, created_ids, db):
        payload = ticket_payload(run_id, "幂等键重试", customer_id)
        headers = {"Idempotency-Key": str(uuid.uuid4())}

        first = emp1.post("/api/tickets", json=payload, headers=headers)
        second = emp1.post("/api/tickets", json=payload, headers=headers)

        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        created_ids.extend([first.json()["data"]["summary"]["id"], second.json()["data"]["summary"]["id"]])

        assert count_tickets_by_title(db, payload["title"]) == 1, (
            "服务端没有识别 Idempotency-Key，重试直接建了第二张单"
        )

@allure.feature("导出")
class TestExport:

    @allure.story("文件")
    @allure.title("导出的响应头是 xlsx，文件名按 RFC 5987 编码")
    @allure.severity(allure.severity_level.NORMAL)
    def test_export_headers(self, emp1):
        resp = emp1.get("/api/tickets/export")

        assert resp.status_code == 200
        assert "spreadsheetml.sheet" in resp.headers["Content-Type"]
        assert "filename*=UTF-8''" in resp.headers["Content-Disposition"]

    @allure.story("行数")
    @allure.title("导出文件的数据行数等于同条件下列表的 total")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_export_row_count_matches_filter(self, emp1, pagination_seed):
        keyword = pagination_seed["keyword"]
        total = emp1.get("/api/tickets", params={"keyword": keyword}).json()["data"]["total"]

        resp = emp1.get("/api/tickets/export", params={"keyword": keyword})

        assert resp.status_code == 200
        rows = _rows_of(resp.content)
        assert len(rows) == total, f"列表命中 {total} 条，导出文件只有 {len(rows)} 行"

    @allure.story("行数")
    @allure.title("导出忽略分页参数：传 size=2 也要导出全部命中行")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_export_ignores_paging(self, emp1, pagination_seed):
        keyword = pagination_seed["keyword"]
        total = emp1.get("/api/tickets", params={"keyword": keyword}).json()["data"]["total"]

        resp = emp1.get("/api/tickets/export", params={"keyword": keyword, "page": 1, "size": 2})

        assert resp.status_code == 200
        assert len(_rows_of(resp.content)) == total, "导出被 size 截断，用户会拿到一份看起来完整其实不全的文件"

    @allure.story("数据边界")
    @allure.title("EMPLOYEE 导出的只有自己报的单")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_export_respects_data_scope(self, emp1, emp2, pagination_seed):
        keyword = pagination_seed["keyword"]

        mine = _rows_of(emp1.get("/api/tickets/export", params={"keyword": keyword}).content)
        others = _rows_of(emp2.get("/api/tickets/export", params={"keyword": keyword}).content)

        assert len(mine) >= 12
        assert others == [], "EMPLOYEE 导出了别人报的工单"
