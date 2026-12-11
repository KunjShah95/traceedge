from __future__ import annotations

import inspect
from functools import wraps


def instrument(tracer, name: str | None = None):
    """Decorator: trace a plain Python function as one agent execution.

    Async functions are supported: a trace that closed before the coroutine ran
    would record nothing useful.
    """

    def decorator(fn):
        trace_name = name or fn.__name__

        if inspect.iscoroutinefunction(fn):

            @wraps(fn)
            async def async_wrapper(*args, **kwargs):
                with tracer.start_trace(trace_name):
                    tracer.record("tool_call", {"function": fn.__name__})
                    try:
                        result = await fn(*args, **kwargs)
                    except Exception as exc:
                        tracer.record(
                            "error",
                            {"error_type": type(exc).__name__, "message": str(exc)},
                            status="error",
                        )
                        raise
                    tracer.record("tool_result", {"function": fn.__name__})
                    return result

            return async_wrapper

        @wraps(fn)
        def wrapper(*args, **kwargs):
            with tracer.start_trace(trace_name):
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
