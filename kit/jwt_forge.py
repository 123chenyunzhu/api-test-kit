"""自签 JWT。

只为一个用例服务：验证「过期 token 必须被拒」。
服务端 seed 出来的账号拿不到过期票，只能拿密钥自己签一张——
密钥只在本机/CI 的测试库里配，托管环境不配这个变量，相关用例自动跳过。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign(payload: dict, secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    h = _b64(json.dumps(header, separators=(",", ":")).encode())
    p = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    return f"{h}.{p}.{_b64(signature)}"


def expired_token(secret: str, user_id: int = 2, username: str = "agent1", role: str = "AGENT") -> str:
    """已过期 60 秒，签名合法。服务端若只看签名不看 exp，就会放行。"""
    now = int(time.time())
    return sign(
        {
            "sub": str(user_id),
            "username": username,
            "name": "李工",
            "role": role,
            "iat": now - 3600,
            "exp": now - 60,
        },
        secret,
    )


def tampered_token(token: str) -> str:
    """保持结构合法，改掉签名中间一位。

    不能改最后一位：32 字节签名的 base64 末字符只有 2 位有效，改它常常解出同一串字节，
    等于没改——用例会「假通过」。
    """
    head, payload, signature = token.split(".")
    middle = len(signature) // 2
    flipped = "A" if signature[middle] != "A" else "B"
    return f"{head}.{payload}.{signature[:middle]}{flipped}{signature[middle + 1:]}"
