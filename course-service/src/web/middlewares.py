from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from uuid import uuid4

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

request_id_var: ContextVar[str]=ContextVar("request_id", default="")

class AppError(Exception):
    def __init__(self,code:str,message:str,status_code:int)->None:
        super().__init__(message)
        self.code=code
        self.message=message 
        self.status_code=status_code 

def _build_error_responce(
    request: Request, code: str, message:str, status_code: int)->JSONResponse:
    req_id=request_id_var.get() or str(uuid4())
    return JSONResponse(
        status_code=status_code,
        media_type="application/problem+json",
        content={
            "error":{
                "code":code,
                "message":message,
                "status_code":status_code,
                "path":request.url.path,
                "request_id":req_id,
            }
        },
        headers={"X-Request-ID":req_id},
    )

async def request_id_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]]
)->Response:
    req_id=request.headers.get("X-Request-ID") or str(uuid4())
    token=request_id_var.set(req_id)
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response
    finally: 
        request_id_var.reset(token)
    

async def app_error_handler(request: Request,exc:Exception)->JSONResponse:
    assert isinstance(exc,AppError)
    return _build_error_responce(request,exc.code,exc.message,exc.status_code)


async def course_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return _build_error_responce(
        request,
        code="COURSE_NOT_FOUND",
        message="Курс не существует",
        status_code=404,
    )


async def conflict_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return _build_error_responce(
        request,
        code="CONFLICT",
        message="Конфликт версий данных",
        status_code=409,
    )

async def validation_error_handler(request:Request,exc:RequestValidationError)->JSONResponse:
    return _build_error_responce(
        request,
        "VALIDATION_ERROR",
        "Ошибка валидации входных данных",
        status_code=422,
        
    )
async def unhandled_error_handler(request:Request,exc:Exception)->JSONResponse:
    return _build_error_responce(
        request,
        code="INTERNAL_ERROR",
        message="Внутренняя ошибка сервера",
        status_code=500,
    )
    
    