from fastapi import HTTPException


class AppError(HTTPException):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(status_code=status, detail={"code": code, "message": message})


def not_found(what: str = "resource") -> AppError:
    return AppError(404, "not_found", f"{what} not found")


def bad_request(message: str, code: str = "bad_request") -> AppError:
    return AppError(400, code, message)


def conflict(message: str, code: str = "conflict") -> AppError:
    return AppError(409, code, message)
