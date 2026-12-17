"""Engine adapters. Each one asks a question and returns the answer plus its sources."""

from __future__ import annotations

from .base import Engine, EngineError, EngineUnavailable

LIVE_ENGINES = ("gemini", "claude")


def make_engine(name: str, options: dict | None = None) -> Engine:
    options = dict(options or {})
    if name == "gemini":
        from .gemini import GeminiEngine

        return GeminiEngine(**options)
    if name == "claude":
        from .claude_cli import ClaudeCodeEngine

        return ClaudeCodeEngine(**options)
    raise EngineUnavailable(f"unknown engine '{name}'. Available: {', '.join(LIVE_ENGINES)}")


__all__ = ["Engine", "EngineError", "EngineUnavailable", "LIVE_ENGINES", "make_engine"]
