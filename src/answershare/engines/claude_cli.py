"""Claude with web search, through Claude Code in headless mode, on your Claude plan.

No API key and no per-call bill: each question counts against your plan's usage instead.
Three guards keep it that way. Each one stops Claude; other engines in the run carry on.

* the API key variables are removed from the child process, and Claude isn't asked if Claude
  Code still reports signing in with an API key;
* Claude stops if your plan reports it is drawing on paid extra usage;
* Claude stops once your plan's usage window reaches `max_plan_utilization` (default 80%).

The last two are read from the answers, so the answer that reports them has already been made.

Each question runs in an empty temporary folder with --safe-mode, no MCP servers and only
the WebSearch tool, so your CLAUDE.md, skills, plugins, hooks and MCP servers can't shape it.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..detect import host_of
from ..models import Question, Reply, Source
from .base import EngineError, EngineUnavailable

DEFAULT_MODEL = "sonnet"
SYSTEM_PROMPT = (
    "You are Claude, a helpful AI assistant. A member of the public is asking you a "
    "question. Search the web when it would help, then answer directly."
)
_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
_BARE_URL = re.compile(r"(?<!\()https?://[^\s)\]>]+")
_KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
             "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")


def find_claude_binary() -> str | None:
    """`claude` on PATH, else the copy bundled with the VS Code (or Cursor) extension."""
    override = os.environ.get("ANSWERSHARE_CLAUDE_BIN")
    if override:
        if not Path(override).is_file():
            raise EngineUnavailable(f"ANSWERSHARE_CLAUDE_BIN points to {override}, which isn't a file. "
                                    "Correct it, or clear it to use the `claude` on your PATH")
        return override
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    home = Path.home()
    exe = "claude.exe" if os.name == "nt" else "claude"
    candidates = []
    for ext_dir in (".vscode", ".vscode-insiders", ".cursor"):
        pattern = str(home / ext_dir / "extensions" / "anthropic.claude-code-*" /
                      "resources" / "native-binary" / exe)
        candidates.extend(glob.glob(pattern))
    if not candidates:
        return None
    return max(candidates, key=lambda p: Path(p).stat().st_mtime)


def parse_stream(lines: list[str]) -> dict:
    """Pull the answer, its cited links, the search results it saw and plan status
    out of Claude Code's stream-json output."""
    out = {
        "text": "",
        "model": "",
        "queries": [],
        "retrieved": [],
        "api_key_source": None,
        "utilization": 0.0,
        "overage": False,
        "is_error": False,
        "error": "",
        "cost_usd_notional": None,
    }
    decoder = json.JSONDecoder()
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            out["model"] = ev.get("model", "")
            out["api_key_source"] = ev.get("apiKeySource")
        elif kind == "rate_limit_event":
            info = ev.get("rate_limit_info") or {}
            out["overage"] = out["overage"] or bool(info.get("isUsingOverage"))
            for w in (info.get("unifiedWindows") or {}).values():
                out["utilization"] = max(out["utilization"], float(w.get("utilization") or 0))
        elif kind == "assistant":
            for block in (ev.get("message") or {}).get("content") or []:
                if block.get("type") == "tool_use" and block.get("name") == "WebSearch":
                    q = (block.get("input") or {}).get("query")
                    if q:
                        out["queries"].append(q)
        elif kind == "user":
            for block in (ev.get("message") or {}).get("content") or []:
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                content = block.get("content")
                if isinstance(content, list):
                    content = "\n".join(
                        c.get("text", "") for c in content if isinstance(c, dict)
                    )
                if not isinstance(content, str):
                    continue
                for m in re.finditer(r"Links:\s*", content):
                    try:
                        links, _ = decoder.raw_decode(content, m.end())
                    except json.JSONDecodeError:
                        continue
                    for link in links if isinstance(links, list) else []:
                        url = (link or {}).get("url")
                        if url:
                            out["retrieved"].append(
                                Source(url=url, title=link.get("title", ""), domain=host_of(url))
                            )
        elif kind == "result":
            out["text"] = ev.get("result") or ""
            out["is_error"] = bool(ev.get("is_error"))
            out["cost_usd_notional"] = ev.get("total_cost_usd")
            if out["is_error"]:
                out["error"] = str(ev.get("result") or ev.get("subtype") or "error")[:300]
    return out


def cited_links(text: str) -> list[Source]:
    """The links Claude put in its answer, in order, without repeats."""
    found: list[Source] = []
    seen = set()
    for label, url in _MD_LINK.findall(text):
        if url not in seen:
            seen.add(url)
            found.append(Source(url=url, title=label.strip(), domain=host_of(url)))
    for url in _BARE_URL.findall(text):
        url = url.rstrip(".,;")
        if url not in seen:
            seen.add(url)
            found.append(Source(url=url, title="", domain=host_of(url)))
    return found


class ClaudeCodeEngine:
    name = "claude"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        min_interval_s: float = 0.0,
        timeout_s: float = 300.0,
        max_plan_utilization: float = 0.8,
        binary: str | None = None,
    ):
        self.model = model
        self.min_interval_s = float(min_interval_s)
        self.timeout_s = float(timeout_s)
        self.max_plan_utilization = float(max_plan_utilization)
        if not 0 < self.max_plan_utilization <= 1:
            raise ValueError("max_plan_utilization is a share between 0 and 1, for example 0.8 for 80%")
        if self.min_interval_s < 0 or self.timeout_s <= 0:
            raise ValueError("min_interval_s can't be negative and timeout_s must be above 0")
        self.binary = binary
        self._stop_reason: str | None = None
        self._unconfirmed = False  # check() couldn't read the sign-in, so the first answer must show it

    def _bin(self) -> str:
        path = self.binary or find_claude_binary()
        if not path:
            raise EngineUnavailable(
                "Claude Code wasn't found. Install it (https://code.claude.com/docs), or set "
                "ANSWERSHARE_CLAUDE_BIN to the path of claude(.exe)"
            )
        return path

    def check(self) -> str:
        """Before any question: is Claude Code signed in to a Claude plan, not something that
        bills per call? Uses `claude auth status`, which makes no model call."""
        binary = self._bin()
        status = self._auth_status(binary)
        if status is None:
            self._unconfirmed = True
            return (f"Claude Code headless ({self.model}) at {binary}. `claude auth status` couldn't be "
                    "read, so the sign-in isn't confirmed yet: a run will start, the first answer is "
                    "checked instead, and Claude stops there unless it shows a plan sign-in (no call made)")
        if not status.get("loggedIn"):
            raise EngineUnavailable("Claude Code isn't signed in. Run: claude auth login")
        method, provider = status.get("authMethod"), status.get("apiProvider") or "firstParty"
        if method != "claude.ai" or provider != "firstParty":
            raise EngineUnavailable(
                f"Claude Code is signed in with {method} ({provider}), which is billed per call. "
                "Sign in with your Claude plan instead: claude auth login"
            )
        plan = status.get("subscriptionType") or "Claude"
        return f"Claude Code headless ({self.model}) at {binary}, signed in to a {plan} plan (no call made)"

    def _auth_status(self, binary: str) -> dict | None:
        try:
            proc = subprocess.run(
                [binary, "auth", "status", "--json"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", env=self._env(), timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        out = proc.stdout or ""
        try:
            data = json.loads(out[out.find("{"):]) if "{" in out else None
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) and "loggedIn" in data else None

    @staticmethod
    def _env() -> dict:
        return {k: v for k, v in os.environ.items() if k not in _KEY_VARS}

    def command(self) -> list[str]:
        return [
            self._bin(),
            "-p",
            "--safe-mode",
            "--disable-slash-commands",
            "--strict-mcp-config",
            "--tools", "WebSearch",
            "--allowedTools", "WebSearch",
            "--permission-mode", "dontAsk",
            "--system-prompt", SYSTEM_PROMPT,
            "--output-format", "stream-json",
            "--verbose",
            "--no-session-persistence",
            "--model", self.model,
        ]

    def ask(self, question: Question) -> Reply:
        if self._stop_reason:
            raise EngineUnavailable(self._stop_reason)
        env = self._env()
        with tempfile.TemporaryDirectory(prefix="answershare-") as empty:
            try:
                proc = subprocess.run(
                    self.command(),
                    input=question.text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=empty,
                    env=env,
                    timeout=self.timeout_s,
                )
            except subprocess.TimeoutExpired:
                raise EngineError(f"Claude Code took longer than {self.timeout_s:.0f}s") from None
        parsed = parse_stream(proc.stdout.splitlines())

        if parsed["api_key_source"] not in (None, "none"):
            self._stop_reason = (
                "Claude Code signed in with an API key, which bills per call. AnswerShare only "
                "runs Claude on a plan sign-in. Remove the key and sign in with your plan."
            )
            raise EngineUnavailable(self._stop_reason)
        if self._unconfirmed and parsed["api_key_source"] is None:
            self._stop_reason = (
                "Claude Code didn't say how it is signed in, before the run or with its first answer, so "
                "Claude stopped in case calls are billed. Update Claude Code, then try again"
            )
            raise EngineUnavailable(self._stop_reason)
        self._unconfirmed = False
        if parsed["overage"]:
            self._stop_reason = "your Claude plan is drawing on paid extra usage, so Claude stopped"
        elif parsed["utilization"] >= self.max_plan_utilization:
            self._stop_reason = (
                f"your Claude plan usage reached {parsed['utilization']:.0%} "
                f"(limit set to {self.max_plan_utilization:.0%}), so Claude stopped"
            )
        if parsed["is_error"] or (proc.returncode != 0 and not parsed["text"]):
            detail = parsed["error"] or (proc.stderr or "").strip()[:300] or f"exit {proc.returncode}"
            raise EngineError(f"Claude Code error: {detail}")

        return Reply(
            text=parsed["text"],
            model=parsed["model"] or self.model,
            sources=cited_links(parsed["text"]),
            retrieved=parsed["retrieved"],
            search_queries=parsed["queries"],
            raw={
                "plan_utilization": parsed["utilization"],
                "cost_usd_notional": parsed["cost_usd_notional"],
            },
        )
