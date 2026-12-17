"""Read metrics the site owner already collects, to sanity-check the probes.

Probes are a sample of questions; first-party numbers are what actually happened on the
site. If the probes say "Gemini names you more often" and Search Console's AI impressions
also rose, the two agree. If they disagree, the memo says so.

Works with any CSV that has a date column and a number column, for example:

* Bing Webmaster Tools, AI Performance export: Date, Citations
* Search Console AI impressions by day: Date, AI impressions
* GA4 sessions from AI assistants, one row per export: Run date, AI assistant sessions 28d
"""

from __future__ import annotations

import csv
import glob
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .config import FirstPartySeries, Project

SNAPSHOT_GAP_DAYS = 26


@dataclass
class SeriesResult:
    name: str
    kind: str
    file: str
    engine_hint: str
    points: list[tuple[str, float]]
    through: str | None
    last: float | None
    previous: float | None
    error: str | None = None
    previous_through: str | None = None  # last day of the period "previous" covers

    @property
    def change(self) -> float | None:
        if self.last is None or self.previous in (None, 0):
            return None
        return (self.last - self.previous) / self.previous

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "file": Path(self.file).name if self.file else "",
            "engine_hint": self.engine_hint,
            "points": self.points,
            "through": self.through,
            "last": self.last,
            "previous": self.previous,
            "previous_through": self.previous_through,
            "change": self.change,
            "error": self.error,
        }


def _parse_date(s: str) -> date | None:
    s = (s or "").strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _parse_number(s: str) -> float | None:
    s = (s or "").strip().replace(",", "").rstrip("%")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def newest_match(pattern: str, root: Path) -> str | None:
    p = Path(pattern)
    full = str(p if p.is_absolute() else root / p)
    matches = sorted(glob.glob(full))
    return matches[-1] if matches else None


def load_series(spec: FirstPartySeries, root: Path) -> SeriesResult:
    path = newest_match(spec.file, root)
    empty = SeriesResult(spec.name, spec.kind, path or "", spec.engine_hint, [], None, None, None)
    if not path:
        empty.error = f"no file matches {spec.file}"
        return empty
    rows: dict[date, float] = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = {spec.date_column, spec.value_column} - set(reader.fieldnames or [])
        if missing:
            empty.error = f"{Path(path).name} has no column {', '.join(sorted(missing))}"
            return empty
        for row in reader:
            if any(row.get(k, "").strip() != v for k, v in spec.where):
                continue
            d = _parse_date(row.get(spec.date_column, ""))
            v = _parse_number(row.get(spec.value_column, ""))
            if d is None or v is None:
                continue
            rows[d] = rows.get(d, 0.0) + v if spec.kind == "daily" else v
    if not rows:
        empty.error = "no usable rows"
        return empty

    days = sorted(rows)
    through = days[-1]
    if spec.kind == "daily":
        def window(end: date) -> float:
            start = end - timedelta(days=27)
            return sum(v for d, v in rows.items() if start <= d <= end)

        last = window(through)
        has_prev = days[0] <= through - timedelta(days=55)
        previous = window(through - timedelta(days=28)) if has_prev else None
        previous_through = (through - timedelta(days=28)).isoformat() if has_prev else None
        # Weekly totals for a small trend line.
        weekly: list[tuple[str, float]] = []
        end = through
        while end >= days[0]:
            start = end - timedelta(days=6)
            weekly.append((end.isoformat(), sum(v for d, v in rows.items() if start <= d <= end)))
            end = start - timedelta(days=1)
        points = list(reversed(weekly))
    else:
        points = [(d.isoformat(), rows[d]) for d in days]
        last = rows[through]
        # Compare with the export about four weeks earlier, so the window lines up with
        # the probes' four-week comparison. A few days' slack allows for a late export.
        # With less history than that, fall back to the export just before.
        earlier = [d for d in days[:-1] if d <= through - timedelta(days=SNAPSHOT_GAP_DAYS)]
        prev_day = earlier[-1] if earlier else (days[-2] if len(days) > 1 else None)
        previous = rows[prev_day] if prev_day else None
        previous_through = prev_day.isoformat() if prev_day else None

    return SeriesResult(
        name=spec.name,
        kind=spec.kind,
        file=path,
        engine_hint=spec.engine_hint,
        points=points,
        through=through.isoformat(),
        last=last,
        previous=previous,
        previous_through=previous_through,
    )


def load_all(project: Project) -> list[SeriesResult]:
    return [load_series(s, project.root) for s in project.firstparty]
