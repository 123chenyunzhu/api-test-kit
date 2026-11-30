"""pytest 装配：环境、账号、数据库、造数工厂、失败现场留存。"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import allure
import pytest
import requests

from kit.client import ApiClient
from kit.config import ROOT, settings
from kit.data import new_run_id, ticket_payload, title_for
from kit.db import Db, DbUnavailable


# ---------------------------------------------------------------- 报告环境信息

def _reset_allure_dir(path: Path) -> None:
    """清空结果目录。Windows 上 rmtree 偶尔会报「目录不是空的」，所以带重试与逐文件兜底。"""
    if path.exists():
        for _ in range(3):
            shutil.rmtree(path, ignore_errors=True)
            if not path.exists():
                break
            for child in path.iterdir():
                try:
                    child.unlink()
                except OSError:
                    pass
            try:
                path.rmdir()
            except OSError:
                time.sleep(0.2)
    path.mkdir(parents=True, exist_ok=True)


def pytest_configure(config: pytest.Config) -> None:
    results = Path(config.getoption("alluredir", default="allure-results"))
    if results:
        # 每次运行前清空：否则上一轮的 result.json 会留在目录里，报告里的总数越跑越多
        _reset_allure_dir(results)
        (results / "environment.properties").write_text(
            "\n".join(
                [
                    f"API={settings.base_url}",
                    f"ENV={settings.env_name}",
                    f"DB={'已配置' if settings.db_configured else '未配置'}",
                    f"PYTEST={pytest.__version__}",
                    f"REQUESTS={requests.__version__}",
                ]
            ),
            encoding="utf-8",
        )


# ---------------------------------------------------------------- 会话级资源

@pytest.fixture(scope="session")
def cfg():
    return settings


@pytest.fixture(scope="session")
def run_id() -> str:
    return new_run_id()


@pytest.fixture(scope="session")
def api(cfg) -> ApiClient:
    client = ApiClient(cfg.base_url, cfg.request_timeout)
    client.wait_healthy(cfg.health_timeout)
    yield client
    client.close()


@pytest.fixture(scope="session")
def tokens(api, cfg) -> dict[str, str]:
    """一次登录，全程复用；登录本身由 test_auth 专项验证。"""
    issued: dict[str, str] = {}
    for key, (username, password) in cfg.accounts.items():
        resp = api.post("/api/auth/login", json={"username": username, "password": password})
        assert resp.status_code == 200, f"{key} 登录失败：{resp.status_code} {resp.text}"
        issued[key] = resp.json()["data"]["token"]
    return issued


@pytest.fixture(scope="session")
def admin(api, tokens) -> ApiClient:
    return api.with_token(tokens["admin"])


@pytest.fixture(scope="session")
def agent1(api, tokens) -> ApiClient:
    return api.with_token(tokens["agent1"])


@pytest.fixture(scope="session")
def agent2(api, tokens) -> ApiClient:
    return api.with_token(tokens["agent2"])


@pytest.fixture(scope="session")
def emp1(api, tokens) -> ApiClient:
    return api.with_token(tokens["employee1"])


@pytest.fixture(scope="session")
def emp2(api, tokens) -> ApiClient:
    return api.with_token(tokens["employee2"])


@pytest.fixture(scope="session")
def db(cfg) -> Db:
    """落库断言专用。库不可达就明确跳过，不用接口结果假装验过库。"""
    try:
        conn = Db.connect(cfg)
    except DbUnavailable as exc:
        pytest.skip(f"数据库不可达，跳过落库断言：{exc}")
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def created_ids() -> list[int]:
    return []


@pytest.fixture(scope="session")
def created_customer_ids() -> list[int]:
    return []


@pytest.fixture(scope="session")
def created_user_ids() -> list[int]:
    return []


@pytest.fixture(scope="session", autouse=True)
def _cleanup(cfg, created_ids, created_customer_ids, created_user_ids):
    """本机/CI 跑完把造的数据删掉；托管环境不清别人的演示数据。"""
    yield
    if not cfg.cleanup:
        return
    try:
        conn = Db.connect(cfg)
    except DbUnavailable:
        return
    try:
        if created_ids:
            marks = ",".join(["%s"] * len(created_ids))
            conn.execute(f"DELETE FROM ticket_activity WHERE ticket_id IN ({marks})", tuple(created_ids))
            conn.execute(f"DELETE FROM ticket WHERE id IN ({marks})", tuple(created_ids))
        if created_customer_ids:
            marks = ",".join(["%s"] * len(created_customer_ids))
            conn.execute(f"DELETE FROM customer WHERE id IN ({marks})", tuple(created_customer_ids))
        if created_user_ids:
            marks = ",".join(["%s"] * len(created_user_ids))
            conn.execute(f"DELETE FROM sys_user WHERE id IN ({marks})", tuple(created_user_ids))
    finally:
        conn.close()


# ---------------------------------------------------------------- 造数

@pytest.fixture(scope="session")
def customer_id(emp1) -> int:
    """取一个启用中的客户，不写死主键。"""
    resp = emp1.get("/api/customers", params={"enabled": "true"})
    assert resp.status_code == 200, resp.text
    customers = resp.json()["data"]
    assert customers, "没有可用客户，无法造单"
    return customers[0]["id"]


@pytest.fixture
def create_ticket(emp1, run_id, created_ids, customer_id):
    """建一张单，返回详情体；所有造出来的 id 都会被清理。"""

    def _create(client: ApiClient | None = None, case: str = "默认单", **overrides) -> dict:
        actor = client or emp1
        payload = ticket_payload(run_id, case, customer_id, **overrides)
        resp = actor.post("/api/tickets", json=payload)
        assert resp.status_code == 200, f"造单失败：{resp.status_code} {resp.text}"
        detail = resp.json()["data"]
        created_ids.append(detail["summary"]["id"])
        return detail

    return _create


@pytest.fixture(scope="session")
def pagination_seed(emp1, admin, run_id, created_ids, customer_id) -> dict:
    """分页用例要一批只有本用例可见的数据：12 张同前缀的待受理单。"""
    ids: list[int] = []
    prefix = title_for(run_id, "分页样本")
    for i in range(12):
        payload = ticket_payload(run_id, f"分页样本-{i:02d}", customer_id, priority="LOW", category="OTHER")
        resp = emp1.post("/api/tickets", json=payload)
        assert resp.status_code == 200, resp.text
        ticket_id = resp.json()["data"]["summary"]["id"]
        ids.append(ticket_id)
        created_ids.append(ticket_id)
    return {"prefix": "分页样本", "ids": ids, "keyword": f"[AT-{run_id}] 分页样本"}


# ---------------------------------------------------------------- 失败现场

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.failed and call.when == "call":
        client = item.funcargs.get("api") or item.funcargs.get("emp1") or item.funcargs.get("admin")
        if isinstance(client, ApiClient):
            client.attach(f"失败现场 · {item.name}")
