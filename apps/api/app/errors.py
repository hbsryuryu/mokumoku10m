"""API の共通エラー形式（docs/api/openapi.md「共通契約」）。

すべてのエラーを `{"error": {"code": "...", "message": "...", "details": {...}}}` の形で返す。
"""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ):
        """業務エラーのHTTP状態・識別コード・表示文言・詳細を保持する。"""
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    """クライアントが共通処理できるcode・message・details形式のエラー本文を作る。"""
    return {"error": {"code": code, "message": message, "details": details or {}}}


# よく使うエラー
def not_authenticated() -> ApiError:
    # コード名は API 仕様書（docs/api/openapi.md）に合わせる。
    """ログインが必要なAPIから返す401エラーを生成する。"""
    return ApiError(status.HTTP_401_UNAUTHORIZED, "UNAUTHENTICATED", "ログインしてください")


def not_found(message: str = "見つかりません", code: str = "NOT_FOUND") -> ApiError:
    # 他人の下書きなど「存在を知られたくないもの」にも 404 を返す（IDOR 対策）。
    """非公開リソースの存在も隠せるよう、共通形式の404エラーを生成する。"""
    return ApiError(status.HTTP_404_NOT_FOUND, code, message)


def listing_not_found() -> ApiError:
    """出品の不存在または閲覧権限不足を表す404エラーを生成する。"""
    return not_found("出品が見つかりません", "LISTING_NOT_FOUND")


def install_error_handlers(app: FastAPI) -> None:
    """業務例外・入力エラー・HTTP例外を共通JSON形式へ変換する処理を登録する。"""
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        """業務エラーに設定されたHTTP状態と安全な詳細をJSON応答へ変換する。"""
        return JSONResponse(status_code=exc.status_code, content=error_body(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        """入力不正のフィールドと理由を422の共通エラー形式にまとめる。"""
        fields = [
            {"field": ".".join(str(part) for part in err["loc"][1:]), "message": err["msg"]}
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=error_body("VALIDATION_ERROR", "入力内容を確認してください", {"fields": fields}),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # 存在しない URL（404）や許可されていないメソッド（405）も同じ形式にそろえる。
        """存在しないURLや不正メソッドを含むHTTP例外を共通エラー形式にする。"""
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(status_code=exc.status_code, content=error_body(code, str(exc.detail)))
