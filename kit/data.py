"""测试数据。

两条规矩：
1. 每次运行带一个 run_id，写进标题里，用例之间互不干扰，脏数据一眼能认出来；
2. 造数只走接口，不往库里硬塞——落库断言的对象必须是真实接口写进去的行。
"""

from __future__ import annotations

import uuid

CUSTOMER_FALLBACK_ID = 1


def new_run_id() -> str:
    return uuid.uuid4().hex[:8]


def title_for(run_id: str, case: str) -> str:
    return f"[AT-{run_id}] {case}"


def ticket_payload(
    run_id: str,
    case: str,
    customer_id: int = CUSTOMER_FALLBACK_ID,
    **overrides,
) -> dict:
    payload = {
        "title": title_for(run_id, case),
        "description": f"自动化用例造的数据，run={run_id}，可直接删除。",
        "priority": "MEDIUM",
        "category": "SOFTWARE",
        "customerId": customer_id,
    }
    payload.update(overrides)
    return payload
