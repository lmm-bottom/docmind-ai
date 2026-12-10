"""统一错误体系

约定：
- HTTP 状态码表达错误类别（404 资源不存在 / 400 业务校验失败 / 422 参数格式错误 / 500 服务器异常）。
- 响应体统一为 `{"error_code": 1, "error_message": "可读文案"}`，前端只需识别这一种格式即可统一弹窗。
- 绝不把堆栈或内部实现细节返回给客户端。
"""
import logging
from typing import Generic, TypeVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger("docmind")

# 业务错误统一使用的错误码；后续可按模块细分（如 1001 表示配额不足）
DEFAULT_ERROR_CODE = 1

T = TypeVar("T")


class Ok(BaseModel, Generic[T]):
    """统一成功响应模型，配合 ``response_model=Ok[XxxOut]`` 使用。

    用泛型而不是直接返回 dict：这样 data 里的 ORM 对象仍能由
    ``from_attributes`` 的响应模型正确序列化，OpenAPI 文档也准确。
    """

    error_code: int = 0
    error_msg: str = ""
    data: T


class BizError(Exception):
    """业务异常：路由层主动抛出，由全局处理器转成统一响应体。"""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        code: int = DEFAULT_ERROR_CODE,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def error_body(message: str, code: int = DEFAULT_ERROR_CODE) -> dict:
    """统一错误响应体"""
    return {"error_code": code, "error_message": message}


def success_body(message: str = "操作成功", data=None) -> dict:
    return {"error_code": 0, "error_msg": message, "data": data}


def _format_validation_error(exc: RequestValidationError) -> str:
    """把参数校验错误压成一行可读文案，不暴露内部结构"""
    parts: list[str] = []
    for err in exc.errors():
        location = ".".join(str(item) for item in err.get("loc", []) if item != "body")
        parts.append(f"{location}: {err.get('msg', '参数有误')}" if location else err.get("msg", "参数有误"))
    return "请求参数有误：" + "；".join(parts) if parts else "请求参数有误"


def register_exception_handlers(app: FastAPI) -> None:
    """注册全局异常处理器：所有错误都输出统一响应体"""

    @app.exception_handler(BizError)
    async def handle_biz_error(request: Request, exc: BizError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=error_body(exc.message, exc.code))

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(detail),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content=error_body(_format_validation_error(exc)))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # 只在服务端日志保留细节，客户端只拿到通用文案
        logger.exception("未捕获异常: %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content=error_body("服务器内部错误，请稍后重试"))
