"""口令哈希、密码规则与登录令牌。

口令用 bcrypt 保存；登录令牌用 HS256 签名的 JWT，带版本号以便改密/退出后立即失效。
"""

import secrets
import string
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

from odplatform.web.errors import AuthenticationError, InvalidInputError

JWT_ALGORITHM = "HS256"
TOKEN_TTL_SECONDS = 24 * 60 * 60
PASSWORD_MIN_BYTES = 8
PASSWORD_MAX_BYTES = 72


def validate_password(password: str) -> None:
    """检查口令长度并抛出用户能看懂的提示。

    Args:
        password: 明文口令。

    Raises:
        InvalidInputError: 口令为空、过短或超过 bcrypt 的 72 字节限制。
    """
    if not isinstance(password, str) or not password:
        raise InvalidInputError("密码不能为空", hint="请输入 8 到 72 字节的密码")
    size = len(password.encode("utf-8"))
    if size < PASSWORD_MIN_BYTES:
        raise InvalidInputError(
            f"密码至少需要 {PASSWORD_MIN_BYTES} 字节",
            hint="请增加密码长度后重试",
        )
    if size > PASSWORD_MAX_BYTES:
        raise InvalidInputError(
            f"密码不能超过 {PASSWORD_MAX_BYTES} 字节",
            hint="请缩短密码；bcrypt 不支持超过 72 字节的口令",
        )


def hash_password(password: str) -> str:
    """校验口令规则后计算 bcrypt 哈希。"""
    validate_password(password)
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """校验明文口令与哈希是否匹配；格式损坏时返回 False。"""
    if not isinstance(password, str) or not password:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False


def generate_password(length: int = 12) -> str:
    """生成包含大小写字母和数字的随机初始口令。"""
    alphabet = string.ascii_letters + string.digits
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(max(length, 8)))
        if (
            any(char.islower() for char in candidate)
            and any(char.isupper() for char in candidate)
            and any(char.isdigit() for char in candidate)
        ):
            return candidate


def generate_secret() -> str:
    """生成用于签名登录令牌的随机密钥。"""
    return secrets.token_urlsafe(48)


def create_access_token(
    user_id: int,
    token_version: int,
    secret: str,
    *,
    ttl_seconds: int = TOKEN_TTL_SECONDS,
) -> str:
    """签发带用户编号、版本号和过期时间的访问令牌。"""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "ver": int(token_version),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, secret: str) -> dict[str, Any]:
    """校验令牌签名与过期时间，失败统一抛 AuthenticationError。"""
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "ver", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("登录已过期", hint="请重新登录") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("登录令牌无效", hint="请重新登录") from exc
    if not isinstance(payload.get("sub"), str) or not isinstance(payload.get("ver"), int):
        raise AuthenticationError("登录令牌无效", hint="请重新登录")
    return payload
