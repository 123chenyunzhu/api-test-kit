"""运行配置。

所有可变项都走环境变量（本地放 .env，CI 里用 secrets / env），
测试代码里不出现地址、账号、库密码，换环境只换 .env。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(key: str, default: str | None = None) -> str | None:
    value = os.getenv(key)
    return value if value not in (None, "") else default


def _env_int(key: str, default: int) -> int:
    raw = _env(key)
    return int(raw) if raw else default


def _env_bool(key: str, default: bool) -> bool:
    raw = _env(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    """一次运行的全部外部依赖。"""

    base_url: str = field(default_factory=lambda: _env("API_BASE_URL", "http://127.0.0.1:8080").rstrip("/"))
    env_name: str = field(default_factory=lambda: _env("TEST_ENV", "local"))
    request_timeout: float = field(default_factory=lambda: float(_env("REQUEST_TIMEOUT", "20")))
    health_timeout: int = field(default_factory=lambda: _env_int("HEALTH_TIMEOUT", 180))

    db_host: str | None = field(default_factory=lambda: _env("DB_HOST"))
    db_port: int = field(default_factory=lambda: _env_int("DB_PORT", 3306))
    db_user: str | None = field(default_factory=lambda: _env("DB_USER"))
    db_password: str | None = field(default_factory=lambda: _env("DB_PASSWORD", ""))
    db_name: str | None = field(default_factory=lambda: _env("DB_NAME"))

    jwt_secret: str | None = field(default_factory=lambda: _env("JWT_SECRET"))
    cleanup: bool = field(default_factory=lambda: _env_bool("KIT_CLEANUP", True))

    admin_user: str = field(default_factory=lambda: _env("ADMIN_USER", "admin"))
    admin_password: str = field(default_factory=lambda: _env("ADMIN_PASSWORD", "Admin@123"))
    agent_user: str = field(default_factory=lambda: _env("AGENT_USER", "agent1"))
    agent_password: str = field(default_factory=lambda: _env("AGENT_PASSWORD", "Agent@123"))
    agent2_user: str = field(default_factory=lambda: _env("AGENT2_USER", "agent2"))
    agent2_password: str = field(default_factory=lambda: _env("AGENT2_PASSWORD", "Agent@123"))
    emp_user: str = field(default_factory=lambda: _env("EMPLOYEE_USER", "employee1"))
    emp_password: str = field(default_factory=lambda: _env("EMPLOYEE_PASSWORD", "Emp@123"))
    emp2_user: str = field(default_factory=lambda: _env("EMPLOYEE2_USER", "employee2"))
    emp2_password: str = field(default_factory=lambda: _env("EMPLOYEE2_PASSWORD", "Emp@123"))

    @property
    def accounts(self) -> dict[str, tuple[str, str]]:
        return {
            "admin": (self.admin_user, self.admin_password),
            "agent1": (self.agent_user, self.agent_password),
            "agent2": (self.agent2_user, self.agent2_password),
            "employee1": (self.emp_user, self.emp_password),
            "employee2": (self.emp2_user, self.emp2_password),
        }

    @property
    def db_configured(self) -> bool:
        return all([self.db_host, self.db_user, self.db_name])


settings = Settings()
