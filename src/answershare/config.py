"""Load a project file (TOML): the brand, its rivals, the questions and the engines."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .models import Brand, Question

INTENTS = ("category", "problem", "comparison", "brand")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class FirstPartySeries:
    """A metric the site owner already collects, used to sanity-check the probes.

    kind = "daily":    one row per day; AnswerShare sums 28-day windows.
    kind = "snapshot": one row per export, each already a 28-day total.
    """

    name: str
    file: str  # path or glob, relative to the project file; the newest match is used
    date_column: str
    value_column: str
    kind: str = "daily"
    where: tuple[tuple[str, str], ...] = ()
    engine_hint: str = ""  # which probe engine this best lines up with, if any


@dataclass(frozen=True)
class Project:
    name: str
    brand: Brand
    rivals: tuple[Brand, ...]
    questions: tuple[Question, ...]
    engines: tuple[str, ...]
    samples: int
    engine_options: dict = field(default_factory=dict)
    firstparty: tuple[FirstPartySeries, ...] = ()
    data_dir: Path = Path("answershare-data")
    root: Path = Path(".")
    description: str = ""

    @property
    def brands(self) -> tuple[Brand, ...]:
        """Your brand first, then rivals."""
        return (self.brand, *self.rivals)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "answershare.sqlite"

    def question(self, qid: str) -> Question:
        for q in self.questions:
            if q.id == qid:
                return q
        raise KeyError(qid)


def _brand(raw: dict, where: str) -> Brand:
    if not isinstance(raw, dict) or not raw.get("name"):
        raise ConfigError(f"{where}: every brand needs a name")
    domains = tuple(_clean_domain(d) for d in raw.get("domains", []))
    return Brand(
        name=str(raw["name"]).strip(),
        aliases=tuple(str(a).strip() for a in raw.get("aliases", []) if str(a).strip()),
        domains=tuple(d for d in domains if d),
    )


def _clean_domain(d: str) -> str:
    d = str(d).strip().lower()
    for prefix in ("https://", "http://"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    d = d.split("/")[0]
    return d.removeprefix("www.")


def load_project(path: str | Path) -> Project:
    path = Path(path).resolve()
    if not path.exists():
        raise ConfigError(f"project file not found: {path}")
    with path.open("rb") as fh:
        raw = tomllib.load(fh)

    meta = raw.get("project", {})
    if "brand" not in raw:
        raise ConfigError("the project file needs a [brand] section")
    brand = _brand(raw["brand"], "[brand]")
    rivals = tuple(_brand(r, f"[[rivals]] #{i + 1}") for i, r in enumerate(raw.get("rivals", [])))

    names = [b.name.casefold() for b in (brand, *rivals)]
    if len(set(names)) != len(names):
        raise ConfigError("brand and rival names must be unique")

    questions = []
    seen = set()
    for i, q in enumerate(raw.get("questions", [])):
        qid = str(q.get("id", "")).strip()
        text = str(q.get("text", "")).strip()
        intent = str(q.get("intent", "category")).strip()
        if not qid or not text:
            raise ConfigError(f"[[questions]] #{i + 1} needs an id and a text")
        if qid in seen:
            raise ConfigError(f"duplicate question id: {qid}")
        if intent not in INTENTS:
            raise ConfigError(f"question {qid}: intent must be one of {', '.join(INTENTS)}")
        seen.add(qid)
        questions.append(Question(qid, text, intent))
    if not questions:
        raise ConfigError("add at least one [[questions]] entry")

    run = raw.get("run", {})
    engines = tuple(run.get("engines", ["gemini", "claude"]))
    samples = int(run.get("samples", 3))
    if samples < 1:
        raise ConfigError("[run] samples must be at least 1")

    series = []
    for i, s in enumerate(raw.get("firstparty", [])):
        try:
            series.append(
                FirstPartySeries(
                    name=s["name"],
                    file=s["file"],
                    date_column=s["date_column"],
                    value_column=s["value_column"],
                    kind=s.get("kind", "daily"),
                    where=tuple((str(k), str(v)) for k, v in s.get("where", {}).items()),
                    engine_hint=s.get("engine_hint", ""),
                )
            )
        except KeyError as e:
            raise ConfigError(f"[[firstparty]] #{i + 1} is missing {e}") from None
        if series[-1].kind not in ("daily", "snapshot"):
            raise ConfigError(f"[[firstparty]] {s['name']}: kind must be daily or snapshot")

    data_dir = Path(meta.get("data_dir", "answershare-data"))
    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir

    return Project(
        name=str(meta.get("name", brand.name)),
        description=str(meta.get("description", "")),
        brand=brand,
        rivals=rivals,
        questions=tuple(questions),
        engines=engines,
        samples=samples,
        engine_options=raw.get("engines", {}),
        firstparty=tuple(series),
        data_dir=data_dir,
        root=path.parent,
    )
