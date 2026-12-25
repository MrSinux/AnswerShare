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
import math
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import FirstPartySeries, Project

# "About four weeks" between two exports of 28-day totals, the same window the runs use.
SNAPSHOT_GAP = (21, 35)
DELIMITERS = (",", ";", "\t")
# A summary row some exports add under the daily rows. It is skipped, not read as a day.
SUMMARY_WORDS = ("total", "totals", "grand total", "sum", "summary")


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
    note: str = ""  # something `check` should point out about a file it could read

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


# Date layouts seen in analytics exports, tried in this order. Day-first comes before
# month-first, so a file whose dates read both ways (every day 12 or less) is read day-first.
DATE_FORMATS = ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y",
                "%m-%d-%Y", "%d %b %Y", "%d-%b-%Y", "%b %d, %Y", "%d %B %Y", "%B %d, %Y")
MONTH_FIRST = {"%d/%m/%Y": "%m/%d/%Y", "%d-%m-%Y": "%m-%d-%Y", "%d.%m.%Y": "%m.%d.%Y"}
DATE_EXAMPLES = "2026-12-13, 20261213, 13/12/2026, 12/13/2026, 13.12.2026, 13 Dec 2026 or Dec 13, 2026"


def _date_text(s: str) -> str:
    """The date without a time after it, as in 2026-12-13T09:00:00Z, 12/13/2026 12:00:00 AM or
    12/13/2026, 9 AM."""
    s = (s or "").strip()
    if len(s) > 10 and s[4:5] == "-":
        return s[:10]
    return re.sub(r"[,\s]+\d{1,2}(:\d{2}.*|\s*[ap]\.?m\.?)$", "", s, flags=re.IGNORECASE)


def _parse_date(s: str, fmt: str = "%Y-%m-%d") -> date | None:
    try:
        return datetime.strptime(_date_text(s), fmt).date()
    except ValueError:
        return None


def _date_format(values: list[str]) -> tuple[str | None, list[str]]:
    """The layout that reads every date in the file, or the best one and the dates it can't read."""
    values = [v for v in values if v.strip()]
    best, best_bad = None, values
    for fmt in DATE_FORMATS:
        bad = [v for v in values if _parse_date(v, fmt) is None]
        if len(bad) < len(best_bad):
            best, best_bad = fmt, bad
        if not bad:
            break
    return best, best_bad


def _parse_number(s: str) -> float | None:
    s = (s or "").strip().replace(",", "").rstrip("%")
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _read_text(path: str) -> str:
    """Exports come as UTF-8 (with or without a BOM), UTF-16 from some spreadsheet tools, or the
    Windows code page."""
    raw = Path(path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def newest_match(pattern: str, root: Path) -> str | None:
    """The last file, by name, that the pattern matches. Only the pattern is a glob: brackets
    and stars in the project folder's own path are taken as plain characters."""
    full = pattern if Path(pattern).is_absolute() else os.path.join(glob.escape(str(root)), pattern)
    matches = sorted(glob.glob(full))
    return matches[-1] if matches else None


def _reader(lines: list[str], wanted: set[str]) -> csv.DictReader:
    """Read as comma-separated, or as semicolon- or tab-separated if that is what finds the
    columns (spreadsheets in many countries export with semicolons)."""
    for delimiter in DELIMITERS:
        reader = csv.DictReader(lines, delimiter=delimiter)
        if wanted <= {(f or "").strip() for f in reader.fieldnames or []}:
            reader.fieldnames = [(f or "").strip() for f in reader.fieldnames]
            return reader
    return csv.DictReader(lines)


def _is_summary(cell: str) -> bool:
    return (cell or "").strip().rstrip(":").casefold() in SUMMARY_WORDS


def load_series(spec: FirstPartySeries, root: Path) -> SeriesResult:
    path = newest_match(spec.file, root)
    empty = SeriesResult(spec.name, spec.kind, path or "", spec.engine_hint, [], None, None, None)
    if not path:
        empty.error = f"no file matches {spec.file}"
        return empty
    rows: dict[date, float] = {}
    try:
        text = _read_text(path)
    except OSError as e:
        empty.error = f"couldn't open {Path(path).name}: {e.strerror or e}"
        return empty
    # Some exports (GA4) start with comment lines; skip them and blank lines.
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    reader = _reader(lines, {spec.date_column, spec.value_column})
    columns = [c for c in reader.fieldnames or [] if c]
    missing = {spec.date_column, spec.value_column, *(k for k, _ in spec.where)} - set(columns)
    if missing:
        empty.error = (f"{Path(path).name} has no column {', '.join(sorted(missing))}. "
                       f"Its columns: {', '.join(columns)}")
        return empty
    kept = [r for r in reader if all((r.get(k) or "").strip() == v for k, v in spec.where)
            and not _is_summary(r.get(spec.date_column))]
    if spec.where and not kept:
        empty.error = (f"no row in {Path(path).name} has "
                       + " and ".join(f'{k} = "{v}"' for k, v in spec.where))
        return empty
    fmt, unreadable = _date_format([r.get(spec.date_column) or "" for r in kept])
    if unreadable:
        empty.error = (f"{len(unreadable)} of {len(kept)} dates in {Path(path).name} aren't in one "
                       f"layout AnswerShare can read (for example \"{unreadable[0]}\"). It reads "
                       f"{DATE_EXAMPLES}, with all four digits of the year")
        return empty
    for row in kept:
        d = _parse_date(row.get(spec.date_column) or "", fmt) if fmt else None
        v = _parse_number(row.get(spec.value_column) or "")
        if d is None or v is None:
            continue
        rows[d] = rows.get(d, 0.0) + v if spec.kind == "daily" else v
    if not rows:
        sample = next((v for r in kept if (v := (r.get(spec.value_column) or "").strip())), "")
        empty.error = (f"no numbers in the column {spec.value_column} of {Path(path).name}"
                       + (f' (for example "{sample}")' if sample else ""))
        return empty
    note = ""
    if fmt in MONTH_FIRST:
        texts = [r.get(spec.date_column) or "" for r in kept if (r.get(spec.date_column) or "").strip()]
        swapped = [_parse_date(t, MONTH_FIRST[fmt]) for t in texts]
        if None not in swapped and swapped != [_parse_date(t, fmt) for t in texts]:
            d = max(rows)
            note = (f"Its dates could be day first or month first; they were read day first, so the last "
                    f"is {d.day} {d:%b %Y}. If that's wrong, write them like {d:%Y}-12-31.")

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
        # Compare with the export closest to four weeks earlier, so the window lines up with
        # the probes' four-week comparison. With none 21 to 35 days back, the change is shown
        # against the export just before, and the memo gives no verdict on it.
        near = [d for d in days[:-1] if SNAPSHOT_GAP[0] <= (through - d).days <= SNAPSHOT_GAP[1]]
        prev_day = (min(near, key=lambda d: abs((through - d).days - 28)) if near
                    else days[-2] if len(days) > 1 else None)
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
        note=note,
    )


def load_all(project: Project) -> list[SeriesResult]:
    return [load_series(s, project.root) for s in project.firstparty]
