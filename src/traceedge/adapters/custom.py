from __future__ import annotations

from functools import wraps


def instrument(tracer, name: str | None = None):
    """Decorator: trace a plain Python function as one agent execution."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            with tracer.start_trace(name or fn.__name__):
                tracer.record("tool_call", {"function": fn.__name__})
                try:
                    result = fn(*args, **kwargs)
                except Exception as exc:
                    tracer.record(
                        "error",
                        {"error_type": type(exc).__name__, "message": str(exc)},
                        status="error",
                    )
                    raise
                tracer.record("tool_result", {"function": fn.__name__})
                return result

        return wrapper

    return decorator
