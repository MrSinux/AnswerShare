"""Gemini with Google Search grounding, through the official google-genai SDK.

On the free tier of Google AI Studio this costs nothing: keep billing switched off on the
key's Google Cloud project and the API answers "quota exhausted" instead of charging.
AnswerShare can't see whether billing is on, so that part is up to you.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request

from ..credentials import gemini_key
from ..detect import host_of
from ..models import Question, Reply, Source
from .base import EngineError, EngineUnavailable

DEFAULT_MODEL = "gemini-2.5-flash"
_REDIRECT_HOST = "vertexaisearch.cloud.google.com"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - urllib API
        return None


def resolve_redirect(url: str, timeout: float = 8.0) -> str:
    """Gemini hides each source behind a short-lived Google redirect. Read the real
    address from the redirect's Location header, without fetching the page itself."""
    if _REDIRECT_HOST not in url:
        return url
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AnswerShare/0.1"})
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
                raise EngineUnavailable(
                    "no Gemini key found. Set GEMINI_API_KEY, or on Windows run "
                    "'cmdkey /generic:AnswerShare/gemini /user:gemini /pass' and paste the key"
                )
            try:
                from google import genai
                from google.genai import types
            except ImportError:
                raise EngineUnavailable(
                    "the Gemini SDK isn't installed. Install with: pip install 'answershare[gemini]'"
                ) from None
            self._client = genai.Client(
                api_key=key, http_options=types.HttpOptions(timeout=180_000)
            )
        return self._client

    def check(self) -> str:
        self._get_client()
        return f"{self.model} with Google Search grounding (key found, no call made)"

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
                    if re.search(r"per ?day|PerDay|daily", msg, re.IGNORECASE):
                        raise EngineUnavailable(
                            "Gemini's free daily quota is used up; try again tomorrow"
                        ) from None
                    if attempt < self.max_retries:
                        attempt += 1
                        time.sleep(30 * attempt)
                        continue
                if e.code in (500, 502, 503, 504) and attempt < self.max_retries:
                    attempt += 1
                    time.sleep(10 * attempt)
                    continue
                if e.code in (401, 403):
                    raise EngineUnavailable(f"Gemini refused the key ({e.code})") from None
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
