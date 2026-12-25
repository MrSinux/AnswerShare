"""Load a project file (TOML): the brand, its rivals, the questions and the engines."""

from __future__ import annotations

import difflib
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .detect import host_of
from .engines import LIVE_ENGINES
from .models import Brand, Question

DEFAULT_PROJECT = "answershare.toml"
INTENTS = ("category", "problem", "comparison", "brand")


# Everything a project file may hold. Anything else is a typo or a setting that doesn't exist, and
# ignoring it would quietly change the numbers or bring back an engine you meant to leave out.
SECTIONS = {
    "project": ("name", "description", "data_dir"),
    "brand": ("name", "aliases", "domains"),
    "rivals": ("name", "aliases", "domains"),
    "run": ("engines", "samples"),
    "engines": LIVE_ENGINES,
    "questions": ("id", "intent", "text"),
    "firstparty": ("name", "file", "date_column", "value_column", "kind", "where", "engine_hint"),
}
LISTS = ("rivals", "questions", "firstparty")  # written as [[name]], once per entry
BACKSLASH = ("In TOML a backslash in \"...\" starts a code, so write Windows paths with forward "
             "slashes: C:/exports/file.csv")


class ConfigError(ValueError):
    pass


def command(project_file: str | Path, verb: str, rest: str = "") -> str:
    """A command the reader can paste as it is, pointing at the same project file."""
    project = "" if str(project_file) == DEFAULT_PROJECT else f' -p "{project_file}"'
    return f"uv run answershare {verb}{project}{' ' + rest if rest else ''}"


def _toml_hint(message: str) -> str:
    """What the common slips look like in Python's TOML messages, and how to fix them."""
    if "Illegal character '\\n'" in message or "Unterminated string" in message:
        return ". A closing quote is probably missing there"
    if "twice" in message or "overwrite" in message:
        return (". The same name is used twice. Rivals, questions and first-party files each need "
                "double brackets, like [[questions]]")
    if "hex value" in message or "Unescaped" in message:
        return f". {BACKSLASH}"
    return ""


def _path_text(value: str, where: str) -> str:
    """TOML reads "exports\\bing.csv" with one backslash as a control character and "ing.csv",
    without an error. No path holds one, so say what happened."""
    if any(unicodedata.category(ch) == "Cc" for ch in value):
        raise ConfigError(f"{where} isn't a path that can be read: {value!r}. {BACKSLASH}")
    return value


def _only_known(raw: dict, allowed: tuple[str, ...], where: str) -> None:
    for key in raw:
        if key in allowed:
            continue
        near = difflib.get_close_matches(str(key), allowed, n=1)
        guess = f' Did you mean "{near[0]}"?' if near else ""
        raise ConfigError(f'unknown setting "{key}" {where}.{guess} Allowed: {", ".join(allowed)}')


def _check_names(raw: dict) -> None:
    """Refuse a misspelt section or setting instead of ignoring it."""
    for key, value in raw.items():
        if key not in SECTIONS:
            near = difflib.get_close_matches(str(key), SECTIONS, n=1)
            shown = (f"[[{near[0]}]]" if near[0] in LISTS else f"[{near[0]}]") if near else ""
            guess = f" Did you mean {shown}?" if near else ""
            raise ConfigError(f'unknown section or setting "{key}" at the top level.{guess} '
                              f"Sections: {', '.join(SECTIONS)}")
        if key in LISTS and isinstance(value, list):
            for i, entry in enumerate(value):
                if isinstance(entry, dict):
                    _only_known(entry, SECTIONS[key], f"in [[{key}]] #{i + 1}")
        elif isinstance(value, dict):
            _only_known(value, SECTIONS[key], f"under [{key}]")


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
    given, path = path, Path(path).resolve()
    if path.is_dir():
        raise ConfigError(f"{path} is a folder. Give the project file inside it with -p")
    if not path.exists():
        raise ConfigError(f"project file not found: {path}. If you have one somewhere else, give its "
                          f"path with -p. To make this one, run: {command(given, 'init')}")
    try:
        # utf-8-sig: Windows PowerShell 5.1 and Notepad save UTF-8 with a byte-order mark.
        raw = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        what = "saved as UTF-8" if isinstance(e, UnicodeDecodeError) else "valid TOML"
        raise ConfigError(f"{path.name} isn't {what}: {e}{_toml_hint(str(e))}") from None
    except OSError as e:
        raise ConfigError(f"couldn't open {path}: {e.strerror or e}") from None
    _check_names(raw)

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
    # Without a list, only Claude is asked: an engine that bills must be named to be used.
    engines = tuple(e.strip().lower() for e in _texts(run.get("engines", ["claude"]), "[run] engines")
                    if e.strip())
    if not engines:
        raise ConfigError(f"[run] engines is empty. Name at least one of: {', '.join(LIVE_ENGINES)}")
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
                    file=_path_text(s["file"], f"[[firstparty]] #{i + 1}: file"),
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
        if series[-1].engine_hint not in ("", *LIVE_ENGINES):
            raise ConfigError(f"[[firstparty]] {s['name']}: engine_hint must be "
                              f"{' or '.join(LIVE_ENGINES)}, or left out")

    data_dir = Path(_path_text(str(meta.get("data_dir", "answershare-data")), "[project] data_dir"))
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
