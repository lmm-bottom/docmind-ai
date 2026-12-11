"""密码哈希与 JWT 签发 / 校验。

两个约定：
- 密码只存 bcrypt hash，任何地方都不记录明文（包括日志）。
- JWT 是无状态的：签发后服务端不留 session，登出由前端丢弃 token 完成。
  这也意味着「立即失效某个 token」需要额外的黑名单，当前阶段不做。
"""
import logging
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from config import JWT_ALGORITHM, JWT_EXPIRE_MINUTES, JWT_SECRET

logger = logging.getLogger(__name__)

# bcrypt 只处理前 72 字节；5.x 起超长输入直接抛错而不是静默截断，
# 所以先截断再喂进去。72 字节 ≈ 24 个汉字，正常密码够用。
_BCRYPT_MAX_BYTES = 72


class TokenError(Exception):
    """token 缺失 / 过期 / 签名不对，由调用方统一转成 401。"""


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    """校验密码。

    ``password_hash`` 可能是历史占位值（例如建库脚本写的 ``!no-login``），
    这种不是合法 bcrypt 串，直接判失败而不是让它抛异常。
    """
    if not password_hash or not password_hash.startswith("$2"):
        return False
    raw = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    try:
        return bcrypt.checkpw(raw, password_hash.encode())
    except ValueError:
        logger.warning("密码 hash 格式非法，按校验失败处理")
        return False


def create_access_token(user_id: int, email: str) -> tuple[str, int]:
    """签发 access token，返回 ``(token, 有效期秒数)``。

    ``sub`` 必须是字符串：PyJWT 2.10+ 会对非字符串 sub 抛错。
    """
    expires_in = JWT_EXPIRE_MINUTES * 60
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM), expires_in


def decode_access_token(token: str) -> dict:
    """解析并校验 token，失败抛 ``TokenError``（文案可直接给用户看）。"""
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("登录已过期，请重新登录") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("登录状态无效，请重新登录") from exc
