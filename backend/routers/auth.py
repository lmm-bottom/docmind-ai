"""注册 / 登录 / 当前用户。

设计取舍：
- 只做 email + password，不发验证邮件（本地项目没有邮件通道）。
- 登录失败统一回「邮箱或密码错误」，不区分账号是否存在，避免被枚举。
- token 无状态，登出由前端丢弃；后端不维护黑名单。
"""
import re
from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from deps import get_current_user
from errors import BizError, Ok
from models import User
from services.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

# 不做完整 RFC 5322 校验：这里只挡明显不是邮箱的输入，
# 真正的有效性由「能不能收到邮件」决定，而当前不发邮件。
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")

PASSWORD_MIN_LEN = 8
# bcrypt 上限是 72 字节，超过会被截断（等于密码变短），所以直接拒绝
PASSWORD_MAX_BYTES = 72

ROLE_USER = "user"
DEFAULT_DAILY_QUOTA = 100


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    # 长度不用 Pydantic 的 min_length：那样会返回英文的 422 文案，
    # 统一交给 _validate_password 出中文提示，前端弹窗才一致。
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_BYTES)


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_BYTES)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    role: str
    daily_quota: int
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    # 秒；前端可以据此提前续期，当前是拿到 401 再重登
    expires_in: int
    user: UserOut


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _validate_email(email: str) -> None:
    if not _EMAIL_RE.match(email):
        raise BizError("邮箱格式不正确", status_code=400)


def _validate_password(password: str) -> None:
    if len(password) < PASSWORD_MIN_LEN:
        raise BizError(f"密码至少 {PASSWORD_MIN_LEN} 位", status_code=400)
    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise BizError("密码过长，请控制在 72 字节以内", status_code=400)


def _token_response(user: User) -> TokenOut:
    token, expires_in = create_access_token(user.id, user.email)
    return TokenOut(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/register",
    response_model=Ok[TokenOut],
    status_code=status.HTTP_201_CREATED,
)
async def register(payload: RegisterIn, db: AsyncSession = Depends(get_db)):
    """注册即登录：直接返回 token，省掉一次登录往返。"""
    email = _normalize_email(payload.email)
    _validate_email(email)
    _validate_password(payload.password)

    if await db.scalar(select(User.id).where(User.email == email)) is not None:
        raise BizError("该邮箱已注册", status_code=409)

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        role=ROLE_USER,
        daily_quota=DEFAULT_DAILY_QUOTA,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        # 并发注册同一邮箱：唯一索引兜底，避免先查后插的竞态
        await db.rollback()
        raise BizError("该邮箱已注册", status_code=409) from exc
    await db.refresh(user)
    return Ok(data=_token_response(user))


@router.post("/login", response_model=Ok[TokenOut])
async def login(payload: LoginIn, db: AsyncSession = Depends(get_db)):
    email = _normalize_email(payload.email)
    user = await db.scalar(select(User).where(User.email == email))

    # 账号不存在和密码错误返回同一句话，避免被用来探测哪些邮箱注册过
    if user is None or not verify_password(payload.password, user.password_hash):
        raise BizError("邮箱或密码错误", status_code=401)

    return Ok(data=_token_response(user))


@router.get("/me", response_model=Ok[UserOut])
async def me(user: User = Depends(get_current_user)):
    """前端启动时用它校验本地 token 是否还有效。"""
    return Ok(data=UserOut.model_validate(user))
