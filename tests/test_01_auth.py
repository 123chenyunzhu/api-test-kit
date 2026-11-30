"""鉴权与权限：token 的签发、失效、越权。"""

import allure
import pytest

from kit.jwt_forge import expired_token, tampered_token

pytestmark = [pytest.mark.auth]


@allure.feature("鉴权")
class TestAuth:

    @allure.story("登录")
    @allure.title("正确的账号密码换到 JWT，返回体带角色与有效期")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_login_success_returns_token(self, api, cfg):
        resp = api.post("/api/auth/login", json={"username": cfg.admin_user, "password": cfg.admin_password})

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["code"] == 0
        assert body["data"]["token"].count(".") == 2, "token 不是三段式 JWT"
        assert body["data"]["expiresIn"] > 0
        assert body["data"]["user"]["role"] == "ADMIN"

    @allure.story("登录")
    @allure.title("密码错误返回 401 / 40101，且不泄露用户是否存在")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_login_wrong_password(self, api, cfg):
        resp = api.post("/api/auth/login", json={"username": cfg.admin_user, "password": "Wrong@123456"})

        assert resp.status_code == 401
        assert resp.json()["code"] == 40101

    @allure.story("登录")
    @allure.title("不存在的用户名与错误密码返回同一个错误码（防枚举）")
    @allure.severity(allure.severity_level.NORMAL)
    def test_login_unknown_user_same_error_code(self, api):
        resp = api.post("/api/auth/login", json={"username": "no-such-user-9527", "password": "Whatever@123"})

        assert resp.status_code == 401
        assert resp.json()["code"] == 40101, "账号不存在时错误码与密码错误不一致，可被用来枚举用户名"

    @allure.story("登录")
    @allure.title("用户名为空白串返回 400 并给出字段级错误")
    @allure.severity(allure.severity_level.NORMAL)
    def test_login_blank_username_rejected(self, api):
        resp = api.post("/api/auth/login", json={"username": "   ", "password": "Admin@123"})

        assert resp.status_code == 400
        assert resp.json()["code"] == 40000
        assert "username" in str(resp.json()["data"]), "参数校验没有指出是哪个字段"

    @allure.story("令牌")
    @allure.title("不带 token 访问业务接口返回 401，且响应仍是统一结构")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_missing_token_returns_401_with_unified_body(self, api):
        resp = api.get("/api/tickets")

        assert resp.status_code == 401
        body = resp.json()
        assert body["code"] == 40100
        assert set(body) >= {"code", "message", "data", "traceId", "timestamp"}, "未登录响应脱离了统一返回体"

    @allure.story("令牌")
    @allure.title("签名被篡改的 token 返回 401")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_tampered_token_rejected(self, api, tokens):
        bad = tampered_token(tokens["admin"])
        hacker = api.with_token(bad)

        resp = hacker.get("/api/tickets")

        assert resp.status_code == 401
        assert resp.json()["code"] == 40100

    @allure.story("令牌")
    @allure.title("已过期的 token 必须被拒（服务端不能只看签名）")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_expired_token_rejected(self, api, cfg):
        if not cfg.jwt_secret:
            pytest.skip("未配置 JWT_SECRET，无法自签过期票（托管环境不暴露密钥）")

        stale = api.with_token(expired_token(cfg.jwt_secret))
        resp = stale.get("/api/tickets")

        assert resp.status_code == 401, "过期 token 仍然能访问业务接口"
        assert resp.json()["code"] == 40100

    @allure.story("权限")
    @allure.title("EMPLOYEE 调用户管理接口返回 403")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_employee_cannot_list_users(self, emp1):
        resp = emp1.get("/api/users")

        assert resp.status_code == 403
        assert resp.json()["code"] == 40300

    @allure.story("停用")
    @allure.title("账号被停用后，已签发的 token 必须立即失效")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_disabled_account_token_rejected(self, admin, api, run_id, created_user_ids):
        username = f"at-{run_id}"
        created = admin.post(
            "/api/users",
            json={"username": username, "password": "Temp@12345", "displayName": "临时账号", "role": "AGENT"},
        )
        assert created.status_code == 200, created.text
        user_id = created.json()["data"]["id"]
        created_user_ids.append(user_id)

        token = api.post(
            "/api/auth/login", json={"username": username, "password": "Temp@12345"}
        ).json()["data"]["token"]
        active = api.with_token(token)
        assert active.get("/api/tickets").status_code == 200, "新账号还不能访问，前置条件不成立"

        disabled = admin.put(f"/api/users/{user_id}", json={"enabled": False})
        assert disabled.status_code == 200, disabled.text

        resp = active.get("/api/tickets")

        assert resp.status_code == 401, (
            "账号已被停用，旧 token 仍能访问业务接口；停用等于没停，直到 token 自然过期"
        )
