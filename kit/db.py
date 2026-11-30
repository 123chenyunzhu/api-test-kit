"""数据库直连。

接口测试只证明「响应对了」，这一层证明「数据真的落对了」：
不经业务代码、不走 ORM，直接拿 SQL 查同一张表。
"""

from __future__ import annotations

import pymysql
from pymysql.cursors import DictCursor

from kit.config import Settings


class DbUnavailable(RuntimeError):
    pass


class Db:
    def __init__(self, conn: pymysql.connections.Connection):
        self._conn = conn

    @classmethod
    def connect(cls, cfg: Settings) -> "Db":
        if not cfg.db_configured:
            raise DbUnavailable("未配置 DB_HOST/DB_USER/DB_NAME")
        try:
            conn = pymysql.connect(
                host=cfg.db_host,
                port=cfg.db_port,
                user=cfg.db_user,
                password=cfg.db_password or "",
                database=cfg.db_name,
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=True,
                connect_timeout=8,
            )
        except pymysql.MySQLError as exc:
            raise DbUnavailable(str(exc)) from exc
        return cls(conn)

    def one(self, sql: str, params: tuple | dict | None = None) -> dict | None:
        with self._conn.cursor() as cur:
            cur.execute(sql, params or ())
            return cur.fetchone()

    def all(self, sql: str, params: tuple | dict | None = None) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params or ())
            return list(cur.fetchall())

    def scalar(self, sql: str, params: tuple | dict | None = None):
        row = self.one(sql, params)
        if row is None:
            return None
        return next(iter(row.values()))

    def execute(self, sql: str, params: tuple | dict | None = None) -> int:
        with self._conn.cursor() as cur:
            return cur.execute(sql, params or ())

    def close(self) -> None:
        try:
            self._conn.close()
        except pymysql.MySQLError:
            pass


# ---- 常用查询：集中在一处，用例里不拼 SQL 字符串 ----

def ticket_row(db: Db, ticket_id: int) -> dict | None:
    return db.one("SELECT * FROM ticket WHERE id = %s", (ticket_id,))


def activities_of(db: Db, ticket_id: int) -> list[dict]:
    return db.all(
        "SELECT * FROM ticket_activity WHERE ticket_id = %s ORDER BY id ASC",
        (ticket_id,),
    )


def count_tickets_by_title(db: Db, title: str) -> int:
    return int(db.scalar("SELECT COUNT(*) AS c FROM ticket WHERE title = %s", (title,)) or 0)


def count_tickets_by_requester(db: Db, requester_id: int) -> int:
    return int(
        db.scalar("SELECT COUNT(*) AS c FROM ticket WHERE requester_id = %s", (requester_id,))
        or 0
    )
