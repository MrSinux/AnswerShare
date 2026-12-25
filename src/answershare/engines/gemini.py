"""Gemini with Google Search grounding, through the official google-genai SDK.

Google Search grounding needs billing on the key's Google Cloud project: in December 2026 the
free tier refuses it on the models open to new keys. Google bills each search the model runs,
which can be several per question (the first 5,000 a month are free), and the model's tokens.
To stay at $0, run with Claude alone.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request

from .. import __version__
from ..credentials import gemini_key, missing_gemini_key_message
from ..detect import host_of
from ..models import Question, Reply, Source
from .base import EngineError, EngineUnavailable

DEFAULT_MODEL = "gemini-3.5-flash-lite"
_REDIRECT_HOST = "vertexaisearch.cloud.google.com"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - urllib API
        return None


def _quota_violations(e) -> list[dict]:
    """The QuotaFailure entries Google attaches to a 429, if any."""
    body = getattr(e, "details", None)
    err = body.get("error", body) if isinstance(body, dict) else {}
    found: list[dict] = []
    for item in (err.get("details") or []) if isinstance(err, dict) else []:
        if isinstance(item, dict) and str(item.get("@type", "")).endswith("QuotaFailure"):
            found += [v for v in item.get("violations") or [] if isinstance(v, dict)]
    return found


def resolve_redirect(url: str, timeout: float = 8.0) -> str:
    """Gemini hides each source behind a short-lived Google redirect. Read the real
    address from the redirect's Location header, without fetching the page itself."""
    if _REDIRECT_HOST not in url:
        return url
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": f"AnswerShare/{__version__}"})
    try:
        opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
        if loc:
            return loc
    except (urllib.error.URLError, TimeoutError, OSError):
        pass
    return url


class GeminiEngine:
    name = "gemini"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        min_interval_s: float = 7.0,
        resolve_sources: bool = True,
        max_retries: int = 3,
    ):
        self.model = model
        self.min_interval_s = float(min_interval_s)
        self.resolve_sources = resolve_sources
        self.max_retries = max_retries
        self._client = None

    def _get_client(self):
        if self._client is None:
            key = gemini_key()
            if not key:
                raise EngineUnavailable(missing_gemini_key_message())
            try:
                from google import genai
                from google.genai import types
            except ImportError:
                raise EngineUnavailable(
                    "the Gemini SDK isn't installed. Install it with: uv sync --extra gemini"
                ) from None
            self._client = genai.Client(
                api_key=key, http_options=types.HttpOptions(timeout=180_000)
            )
        return self._client

    def check(self) -> str:
        self._get_client()
        return f"{self.model} with Google Search grounding (key found; billing isn't checked; no call made)"

    def ask(self, question: Question) -> Reply:
        from google.genai import errors, types

        client = self._get_client()
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )
        attempt = 0
        while True:
            try:
                resp = client.models.generate_content(
                    model=self.model, contents=question.text, config=config
                )
                break
            except errors.APIError as e:
                msg = str(e)
                if e.code == 429:
                    zero = [v for v in _quota_violations(e) if str(v.get("quotaValue")) == "0"]
                    if zero:  # waiting won't help: this key's tier allows none of these requests
                        what = zero[0].get("quotaMetric") or zero[0].get("quotaId") or "this request"
                        raise EngineUnavailable(
                            f"Gemini's tier for this key allows no {self.model} requests with Google "
                            f"Search (quota {what} is 0). That needs billing on the key's Google "
                            "Cloud project. To run without it, use --engines claude"
                        ) from None
                    if re.search(r"per ?day|PerDay|daily", msg, re.IGNORECASE):
                        raise EngineUnavailable(
                            "Gemini's daily quota is used up; finish tomorrow with --resume"
                        ) from None
                    if attempt < self.max_retries:
                        attempt += 1
                        time.sleep(30 * attempt)
                        continue
                    said = (getattr(e, "message", None) or msg).split(". For more information")[0]
                    raise EngineUnavailable(
                        f"Gemini still refused for quota after {attempt + 1} tries ({said}). "
                        "Finish later with --resume"
                    ) from None
                if e.code in (500, 502, 503, 504) and attempt < self.max_retries:
                    attempt += 1
                    time.sleep(10 * attempt)
                    continue
                if e.code in (401, 403):
                    raise EngineUnavailable(f"Gemini refused the key ({e.code})") from None
                if e.code == 402:
                    raise EngineUnavailable(
                        "Gemini refused the call for payment (402): the key's project has no prepaid "
                        "credits or billing, so nothing was charged. To run at $0, use --engines claude"
                    ) from None
                if e.code == 404:
                    said = (getattr(e, "message", None) or msg).split(". We recommend")[0]
                    raise EngineUnavailable(f"Gemini can't use {self.model} with this key: {said}") from None
                raise EngineError(f"Gemini error {e.code}: {msg[:300]}") from None

        text = resp.text or ""
        cand = resp.candidates[0] if resp.candidates else None
        gm = getattr(cand, "grounding_metadata", None)
        sources: list[Source] = []
        seen = set()
        for chunk in (getattr(gm, "grounding_chunks", None) or []):
            web = getattr(chunk, "web", None)
            if not web or not web.uri:
                continue
            url = resolve_redirect(web.uri) if self.resolve_sources else web.uri
            if url in seen:
                continue
            seen.add(url)
            site = web.domain or (web.title if "." in (web.title or "") else "") or url
            sources.append(Source(url=url, title=web.title or "", domain=host_of(site)))
        queries = list(getattr(gm, "web_search_queries", None) or [])
        usage = getattr(resp, "usage_metadata", None)
        raw = {
            "grounded": bool(sources),
            "model_version": getattr(resp, "model_version", None),
            "finish_reason": str(getattr(cand, "finish_reason", "")) if cand else None,
            "prompt_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
        }
        if not text and cand is None:
            raise EngineError("Gemini returned no answer (possibly blocked)")
        return Reply(
            text=text,
            model=getattr(resp, "model_version", None) or self.model,
            sources=sources,
            retrieved=[],
            search_queries=queries,
            raw=raw,
        )
