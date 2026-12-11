import re

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException

_HTTP_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "unprocessable_entity",
    429: "too_many_requests",
    500: "internal_server_error",
    502: "bad_gateway",
    503: "service_unavailable",
}


def _code_for(status: int) -> str:
    return _HTTP_CODES.get(status, f"http_{status}")


def error_body(status: int, message: str) -> dict:
    return {"code": _code_for(status), "message": message}


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict):
        message = (
            detail.get("message")
            or detail.get("error")
            or detail.get("detail")
            or str(detail)
        )
        # Allow handlers to specify a semantic error code (e.g. "session_revoked")
        # via the detail dict; fall back to the generic HTTP-status code map.
        code = detail.get("code") or _code_for(exc.status_code)
        content = {"code": code, "message": message}
        # Pass through any structured payload beyond code/message (e.g. a
        # calendar conflict's per-attendee overlap list) under "details" so
        # the frontend can render specifics instead of a flat string.
        extra = {
            k: v
            for k, v in detail.items()
            if k not in ("message", "error", "detail", "code")
        }
        if extra:
            content["details"] = extra
    else:
        message = str(detail)
        content = error_body(exc.status_code, message)
    return JSONResponse(
        status_code=exc.status_code,
        content=content,
        headers=getattr(exc, "headers", None),
    )


# ── 422: request validation ─────────────────────────────────────────────────
#
# Pydantic's own wording ("Input should be greater than or equal to 0",
# "String should have at most 255 characters", "Value error, …") reached users
# verbatim and named no field (QA common bug CB-18). Each error is rewritten as
# "<Field label> <plain rule>" and also returned per field under
# ``details.fields`` (key = dotted location without the leading "body"), so a
# form can show it under the input. Every error is reported at once, so a form
# with three missing required fields lists all three, not one per submit.


def _humanize(key: str) -> str:
    if key.endswith("_id") and len(key) > 3:
        key = key[:-3]
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Value"


_SOURCES = ("body", "query", "path", "header", "cookie")


def _field_loc(loc: tuple) -> tuple:
    """Drop only the leading source marker — a field may itself be named "body"."""
    return loc[1:] if loc and loc[0] in _SOURCES else loc


def _field_key(loc: tuple) -> str:
    return ".".join(str(p) for p in _field_loc(loc))


def _label(loc: tuple) -> str:
    loc = _field_loc(loc)
    names = [p for p in loc if isinstance(p, str)]
    rows = [p for p in loc if isinstance(p, int)]
    label = _humanize(names[-1]) if names else "Value"
    if rows:
        label = f"Row {rows[-1] + 1}: {label}"
    return label


def _num(value) -> str:
    """1000000.0 → "1000000"; Decimal("12.50") stays "12.50"."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _plain(error: dict) -> str:
    kind = error.get("type", "")
    ctx = error.get("ctx") or {}
    label = _label(tuple(error.get("loc") or ()))
    raw = error.get("msg", "is invalid")

    if kind in ("value_error", "assertion_error"):
        # A validator's own ValueError text is already written for a person.
        original = ctx.get("error")
        text = str(original) if original is not None else raw
        return re.sub(r"^(Value|Assertion) error,\s*", "", text)
    if kind == "missing":
        return f"{label} is required."
    if kind == "greater_than_equal":
        bound = ctx.get("ge")
        if str(bound) in ("0", "0.0"):
            return f"{label} can't be negative."
        return f"{label} must be {_num(bound)} or more."
    if kind == "greater_than":
        bound = ctx.get("gt")
        if str(bound) in ("0", "0.0"):
            return f"{label} must be greater than zero."
        return f"{label} must be greater than {_num(bound)}."
    if kind == "less_than_equal":
        return f"{label} must be {_num(ctx.get('le'))} or less."
    if kind == "less_than":
        return f"{label} must be less than {_num(ctx.get('lt'))}."
    if kind == "string_too_long":
        return f"{label} must be {ctx.get('max_length')} characters or fewer."
    if kind == "string_too_short":
        if ctx.get("min_length") == 1:
            return f"{label} is required."
        return f"{label} must be at least {ctx.get('min_length')} characters."
    if kind in ("too_long", "too_short"):
        return f"{label}: {raw}."
    if kind == "int_from_float":
        return f"{label} must be a whole number."
    if kind in (
        "int_parsing",
        "int_type",
        "float_parsing",
        "float_type",
        "decimal_parsing",
        "decimal_type",
        "finite_number",
    ):
        return f"{label} must be a number."
    if kind == "decimal_max_places":
        return f"{label} can have at most {ctx.get('decimal_places')} decimal places."
    if kind in ("decimal_max_digits", "decimal_whole_digits"):
        return f"{label} is too large."
    if kind.startswith("datetime"):
        return f"{label} must be a valid date and time."
    if kind.startswith("date"):
        return f"{label} must be a valid date."
    if kind.startswith("time"):
        return f"{label} must be a valid time."
    if kind in ("enum", "literal_error"):
        return f"{label} must be one of: {ctx.get('expected', 'the listed options')}."
    if kind.startswith("uuid"):
        return f"{label} is not a valid selection."
    if kind.startswith("bool"):
        return f"{label} must be yes or no."
    if kind == "string_pattern_mismatch":
        return f"{label} has an invalid format."
    if kind == "string_type":
        return f"{label} must be text."
    if kind == "json_invalid":
        return "The request body isn't valid JSON."
    return f"{label}: {raw}"


def validation_error_content(errors: list[dict]) -> dict:
    fields: dict[str, str] = {}
    messages: list[str] = []
    for error in errors:
        text = _plain(error)
        key = _field_key(tuple(error.get("loc") or ()))
        # A model-level validator can name the field it is about by raising
        # core.validators.FieldValueError — attach it there, not to the form;
        # on a row of a list (`suppliers.0`), to that row's field. A name
        # that already carries its path (`recurrence.until`) is kept as is.
        original = (error.get("ctx") or {}).get("error")
        field = getattr(original, "field", None)
        if field:
            nested = key and field != key and not field.startswith(f"{key}.")
            key = f"{key}.{field}" if nested else field
        if key and key not in fields:
            fields[key] = text
        if text not in messages:
            messages.append(text)
    sentences = all(m.rstrip().endswith((".", "!", "?")) for m in messages)
    joined = (" " if sentences else "; ").join(messages)
    body = error_body(422, joined or "Some fields are invalid.")
    if fields:
        body["details"] = {"fields": fields}
    return body


async def request_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=validation_error_content(list(exc.errors())),
    )


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    response = JSONResponse(
        status_code=429,
        content=error_body(429, "Too many requests. Please slow down."),
    )
    # Inject Retry-After and X-RateLimit-* headers the same way slowapi's
    # default handler does, so clients and tests can read the backoff time.
    response = request.app.state.limiter._inject_headers(
        response, request.state.view_rate_limit
    )
    return response


def register_exception_handlers(app) -> None:
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(
        RequestValidationError, request_validation_exception_handler
    )
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
