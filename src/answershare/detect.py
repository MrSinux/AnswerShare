"""Deterministic rules that turn an answer into counts. No AI is used to score.

For each brand in an answer we record:

* mentioned  - the answer's visible text names the brand (its name or an alias)
* position   - 1 if it is the first tracked brand named, 2 if second, and so on
* cited      - one of the brand's domains is in the engine's list of cited sources
* retrieved  - the engine looked at one of the brand's pages but did not cite it
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlparse

from .models import Answer, Brand, Source

_MD_LINK_TARGET = re.compile(r"\]\(\s*<?[^)\s>]+>?\s*\)")
_RAW_URL = re.compile(r"https?://[^\s)\]>]+")
_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})


def visible_text(text: str) -> str:
    """The words a reader sees: markdown link targets and bare URLs removed.

    Link *labels* stay, because a reader sees them. A brand that appears only inside a
    URL is not counted as named; that case is covered by the citation check instead.
    """
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    text = _MD_LINK_TARGET.sub("]", text)
    return _RAW_URL.sub(" ", text)


@lru_cache(maxsize=1024)
def term_pattern(term: str) -> re.Pattern[str]:
    """Case-insensitive, whole-word pattern; spaces in a term also match '-' or nothing.

    "Maple Den" matches "maple den", "Maple-Den" and "MapleDen", but not "mapledental".
    """
    parts = [p for p in re.split(r"[\s\-]+", unicodedata.normalize("NFKC", term).strip()) if p]
    if not parts:
        raise ValueError("empty brand term")
    body = r"(?:\s+|\s*-\s*)?".join(re.escape(p) for p in parts)
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE)


def mention_offsets(text: str, brands: tuple[Brand, ...]) -> dict[str, int]:
    """First character offset at which each named brand appears.

    When one brand's match sits inside a longer match for a different brand (say a
    rival called "Nest" inside "Nest Payroll"), only the longer match counts.
    """
    vt = visible_text(text)
    spans: list[tuple[int, int, str]] = []
    for b in brands:
        for term in b.terms:
            for m in term_pattern(term).finditer(vt):
                spans.append((m.start(), m.end(), b.name))
    kept = [
        s
        for s in spans
        if not any(
            o[2] != s[2] and o[0] <= s[0] and s[1] <= o[1] and (o[1] - o[0]) > (s[1] - s[0])
            for o in spans
        )
    ]
    first: dict[str, int] = {}
    for start, _end, name in kept:
        if name not in first or start < first[name]:
            first[name] = start
    return first


def host_of(url_or_host: str) -> str:
    """The site of a URL or host, lower case, without "www." or a port. Text that isn't a
    usable address (say a placeholder like https://[your-store].example) gives ""."""
    s = (url_or_host or "").strip().lower()
    if "://" in s:
        try:
            s = urlparse(s).hostname or ""
        except ValueError:
            return ""
    s = s.split("/")[0].split("@")[-1].split(":")[0]
    return s.removeprefix("www.")


def source_host(src: Source) -> str:
    """The site a source belongs to. Engines that hide the URL behind a redirect
    (Gemini) report the site separately, so prefer that when it is set."""
    return host_of(src.domain) if src.domain else host_of(src.url)


def matches_domain(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains if d)


@dataclass(frozen=True)
class BrandHit:
    brand: str
    mentioned: bool
    position: int | None
    cited: bool
    retrieved: bool


def score_answer(answer: Answer, brands: tuple[Brand, ...]) -> dict[str, BrandHit]:
    offsets = mention_offsets(answer.text, brands)
    order = sorted(offsets, key=offsets.get)
    cited_hosts = {source_host(s) for s in answer.sources}
    seen_hosts = {source_host(s) for s in answer.retrieved}
    hits = {}
    for b in brands:
        cited = any(matches_domain(h, b.domains) for h in cited_hosts)
        looked = any(matches_domain(h, b.domains) for h in seen_hosts)
        hits[b.name] = BrandHit(
            brand=b.name,
            mentioned=b.name in offsets,
            position=order.index(b.name) + 1 if b.name in offsets else None,
            cited=cited,
            retrieved=looked and not cited,
        )
    return hits
