"""Engine adapters. Each one asks a question and returns the answer plus its sources."""

from __future__ import annotations

import inspect

from .base import Engine, EngineError, EngineUnavailable

LIVE_ENGINES = ("gemini", "claude")


def make_engine(name: str, options: dict | None = None) -> Engine:
    options = dict(options or {})
    if name == "gemini":
        from .gemini import GeminiEngine as cls
    elif name == "claude":
        from .claude_cli import ClaudeCodeEngine as cls
    else:
        raise EngineUnavailable(f"unknown engine '{name}'. Available: {', '.join(LIVE_ENGINES)}")
    allowed = [p for p in inspect.signature(cls).parameters if p != "self"]
    unknown = sorted(set(options) - set(allowed))
    if unknown:
        raise EngineUnavailable(
            f"unknown setting {', '.join(unknown)} under [engines.{name}]. "
            f"Allowed: {', '.join(allowed)}"
        )
    try:
        return cls(**options)
    except (TypeError, ValueError) as e:
        raise EngineUnavailable(f"bad setting under [engines.{name}]: {e}") from None


__all__ = ["Engine", "EngineError", "EngineUnavailable", "LIVE_ENGINES", "make_engine"]
