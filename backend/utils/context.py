"""
Request-scoped context storage.

`RequestContextMiddleware` populates these `ContextVar`s at the start of
each request; the logging filter and any downstream code can read them
without threading a `request_id` parameter through every function call.
"""

from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
user_id_var: ContextVar[str] = ContextVar("user_id", default="-")


def get_request_id() -> str:
    return request_id_var.get()


def get_user_id() -> str:
    return user_id_var.get()
