"""Load a project file (TOML): the brand, its rivals, the questions and the engines."""

from __future__ import annotations

import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .detect import host_of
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
    file: str  # path or glob, relative to the project file; the last match by name is used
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


def _table(raw: dict, key: str, where: str) -> dict:
    value = raw.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table, written as [{where.strip('[]')}]")
    return value


def _tables(raw: dict, key: str) -> list[dict]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ConfigError(f"{key} must be written as [[{key}]] entries")
    return value


def _texts(value, where: str) -> list[str]:
    """A list of strings. A single string is taken as a one-item list, not split into letters."""
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f'{where} must be a list of text, for example ["one", "two"]')
    return value


def _brand(raw: dict, where: str) -> Brand:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
        raise ConfigError(f"{where}: every brand needs a name")
    name = raw["name"].strip()
    aliases = tuple(a.strip() for a in _texts(raw.get("aliases", []), f"{where} aliases") if a.strip())
    for term, what in ((name, "name"), *((a, "alias") for a in aliases)):
        if not _searchable(term):
            raise ConfigError(f'{where}: the {what} "{term}" has no letters or numbers, so it can\'t be '
                              "looked for in answers. Use the brand's name as people write it")
    domains = []
    for d in _texts(raw.get("domains", []), f"{where} domains"):
        clean = _clean_domain(d)
        if not _searchable(clean):
            raise ConfigError(f'{where}: the domain "{d}" isn\'t a site address. '
                              'Write it like "mybrand.example"')
        domains.append(clean)
    return Brand(name=name, aliases=aliases, domains=tuple(domains))


def _searchable(term: str) -> bool:
    """Whether a name, alias or domain leaves something to match once punctuation is set aside."""
    return any(ch.isalnum() for ch in unicodedata.normalize("NFKC", term))


def _clean_domain(d: str) -> str:
    """A domain as answers' sources report it: no scheme, path, port or "www."."""
    d = re.sub(r"^[a-z][a-z0-9+.\-]*://", "", str(d).strip().lower())
    return host_of(d)


def load_project(path: str | Path) -> Project:
    path = Path(path).resolve()
    if not path.exists():
        raise ConfigError(f"project file not found: {path}")
    try:
        # utf-8-sig: Windows PowerShell 5.1 and Notepad save UTF-8 with a byte-order mark.
        raw = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"{path.name} isn't valid TOML (saved as UTF-8?): {e}") from None

    meta = _table(raw, "project", "[project]")
    if "brand" not in raw:
        raise ConfigError("the project file needs a [brand] section")
    brand = _brand(raw["brand"], "[brand]")
    rivals = tuple(_brand(r, f"[[rivals]] #{i + 1}") for i, r in enumerate(_tables(raw, "rivals")))

    names = [b.name.casefold() for b in (brand, *rivals)]
    if len(set(names)) != len(names):
        raise ConfigError("brand and rival names must be unique")

    questions = []
    seen = set()
    for i, q in enumerate(_tables(raw, "questions")):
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

    run = _table(raw, "run", "[run]")
    engines = tuple(_texts(run.get("engines", ["gemini", "claude"]), "[run] engines"))
    samples = run.get("samples", 3)
    if not isinstance(samples, int) or isinstance(samples, bool) or samples < 1:
        raise ConfigError("[run] samples must be a whole number, 1 or more")
    engine_options = _table(raw, "engines", "[engines]")
    for name, options in engine_options.items():
        if not isinstance(options, dict):
            raise ConfigError(f"[engines.{name}] must be a table of settings")

    series = []
    for i, s in enumerate(_tables(raw, "firstparty")):
        for key in ("name", "file", "date_column", "value_column", "kind", "engine_hint"):
            if key in s and not isinstance(s[key], str):
                raise ConfigError(f"[[firstparty]] #{i + 1}: {key} must be text")
        if not isinstance(s.get("where", {}), dict):
            raise ConfigError(f"[[firstparty]] #{i + 1}: where must be a table, "
                              'for example where = { Source = "ChatGPT" }')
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

    data_dir = Path(str(meta.get("data_dir", "answershare-data")))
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
        engine_options=engine_options,
        firstparty=tuple(series),
        data_dir=data_dir,
        root=path.parent,
    )
