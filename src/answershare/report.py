"""Turn stored answers into the numbers the dashboard and the memo show.

Everything is recomputed from the raw answers, so the numbers always match the current
brand names, aliases and domains in the project file.

Key rule: a brand's rates only count questions that don't already name that brand.
"Is Ledgerline any good?" will always mention Ledgerline; that tells you nothing about
whether AI recommends it unprompted.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime

from . import firstparty, stats
from .config import Project
from .detect import BrandHit, mention_offsets, score_answer, source_host
from .models import Answer, Run
from .runner import asked_questions
from .store import Store

ALL = "all"
FALSE_DISCOVERY_RATE = 0.05
BASELINE_DAYS = 28
BASELINE_SLACK_DAYS = 7  # "about four weeks back" means 21 to 35 days before the latest run


def _date(iso: str) -> str:
    return (iso or "")[:10]


class Scored:
    """Answers of one run with their per-brand hits."""

    def __init__(self, project: Project, answers: list[Answer]):
        self.project = project
        self.answers = answers
        self.hits: list[dict[str, BrandHit]] = [score_answer(a, project.brands) for a in answers]

    def engines(self) -> list[str]:
        return sorted({a.engine for a in self.answers})

    def cells(self, brand: str, metric: str, unprompted: dict) -> dict:
        """{(question_id, engine): (hits, answers)} over questions that don't name the brand."""
        out: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
        for a, h in zip(self.answers, self.hits, strict=True):
            if brand not in unprompted.get(a.question_id, ()):
                continue
            out[a.question_id, a.engine][0] += int(_value(h[brand], metric))
            out[a.question_id, a.engine][1] += 1
        return {cell: (k, n) for cell, (k, n) in out.items()}

    def tries(self, brand: str, metric: str, unprompted: dict) -> dict:
        """{(question_id, engine): {try number: hit}} over questions that don't name the brand."""
        out: dict[tuple[str, str], dict[int, bool]] = defaultdict(dict)
        for a, h in zip(self.answers, self.hits, strict=True):
            if brand in unprompted.get(a.question_id, ()):
                out[a.question_id, a.engine][a.sample] = _value(h[brand], metric)
        return dict(out)

    def groups(self, brand: str, engine: str, metric: str, unprompted: dict,
               only: tuple[str, ...] | None = None) -> dict:
        """{question_id: (hits, answers)} over questions that don't name the brand. With
        engine "all", `only` keeps just those engines."""
        return _by_question(self.cells(brand, metric, unprompted),
                            lambda q, e: (e == engine) if engine != ALL else (only is None or e in only))


def _value(hit, metric: str) -> bool:
    return {"mention": hit.mentioned, "citation": hit.cited, "top": hit.position == 1}[metric]


def _same_tries(was: dict, now: dict, keep) -> tuple[dict, dict]:
    """Both runs cut down to the tries they share: for each question and engine pair, only the
    try numbers both runs hold. An engine that stopped part-way in one run then weighs the same
    in the other, so the pooled rate can't move just because the mix of engines changed."""
    cut_was, cut_now = {}, {}
    for cell in was.keys() & now.keys():
        if not keep(*cell):
            continue
        same = was[cell].keys() & now[cell].keys()
        if same:
            cut_was[cell] = (sum(was[cell][t] for t in same), len(same))
            cut_now[cell] = (sum(now[cell][t] for t in same), len(same))
    return cut_was, cut_now


def _by_question(cells: dict, keep) -> dict:
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for (q, e), (k, n) in cells.items():
        if keep(q, e):
            out[q][0] += k
            out[q][1] += n
    return {q: (k, n) for q, (k, n) in out.items()}


def unprompted_map(project: Project) -> dict[str, set[str]]:
    """For each question, the brands it does NOT name (the ones it can fairly test)."""
    names = {b.name for b in project.brands}
    return {
        q.id: names - set(mention_offsets(q.text, project.brands)) for q in project.questions
    }


def known_answers(project: Project, answers: list[Answer]) -> list[Answer]:
    """Answers to questions still in the project file. A question that was removed or given a
    new id leaves its old answers in the database; they are kept there but not counted."""
    known = {q.id for q in project.questions}
    return [a for a in answers if a.question_id in known]


def _missing(project: Project, run: Run, answers: list[Answer]) -> dict[str, list[int]]:
    """{engine: [answers it gave, answers it should have]} for each engine that fell short in a
    run: it stopped part-way, or some of its calls failed."""
    due = len(asked_questions(project, run)) * run.samples
    gave = Counter(a.engine for a in answers)
    return {e: [gave[e], due] for e in run.engines if gave[e] < due}


def _metrics(scored: Scored, project: Project, unprompted: dict, seed: int) -> dict:
    out: dict[str, dict] = {}
    open_questions = {q for q, free in unprompted.items() if free == {b.name for b in project.brands}}
    for engine in [ALL, *scored.engines()]:
        per_brand = {}
        voice_counts = Counter()
        for a, h in zip(scored.answers, scored.hits, strict=True):
            if (engine == ALL or a.engine == engine) and a.question_id in open_questions:
                for b, hit in h.items():
                    voice_counts[b] += int(hit.mentioned)
        voice_total = sum(voice_counts.values())
        asked = {a.question_id for a in scored.answers if engine in (ALL, a.engine)}
        for i, b in enumerate(project.brands):
            row = {}
            for j, metric in enumerate(("mention", "citation", "top")):
                g = scored.groups(b.name, engine, metric, unprompted)
                row[metric] = stats.rate(list(g.values()), seed=seed + 31 * i + 7 * j).as_dict()
            row["voice"] = voice_counts[b.name] / voice_total if voice_total else None
            row["questions"] = sum(1 for q in asked if b.name in unprompted[q])
            row["asked"] = len(asked)
            per_brand[b.name] = row
        out[engine] = per_brand
    return out


def _matrix(scored: Scored, project: Project, unprompted: dict) -> list[dict]:
    focus = project.brand.name
    cells: dict[tuple[str, str], list] = {}
    for a, h in zip(scored.answers, scored.hits, strict=True):
        cells.setdefault((a.question_id, a.engine), []).append(h)
    rows = []
    for q in project.questions:
        row = {
            "id": q.id,
            "text": q.text,
            "intent": q.intent,
            "names_brand": focus not in unprompted[q.id],
            "engines": {},
        }
        for engine in scored.engines():
            k = n = cited = 0
            rivals: Counter = Counter()
            for h in cells.get((q.id, engine), []):
                n += 1
                k += int(h[focus].mentioned)
                cited += int(h[focus].cited)
                for r in project.rivals:
                    rivals[r.name] += int(h[r.name].mentioned)
            if n:
                row["engines"][engine] = {
                    "k": k,
                    "n": n,
                    "cited": cited,
                    "stability": stats.stability(k, n),
                    "rivals": {r: c for r, c in rivals.most_common() if c},
                }
        rows.append(row)
    return rows


def _sources(scored: Scored, project: Project, unprompted: dict) -> list[dict]:
    focus = project.brand.name
    owner_of = {}
    by_domain: dict[str, dict] = {}
    for a, h in zip(scored.answers, scored.hits, strict=True):
        gap = not h[focus].mentioned and any(h[r.name].mentioned for r in project.rivals)
        # Answers that leave you out on questions that don't name you, rivals or not. Used
        # when no tracked rival is named at all, so there are no rival gaps to count.
        miss = not h[focus].mentioned and focus in unprompted[a.question_id]
        hosts_seen = set()
        for s in a.sources:
            host = source_host(s)
            if not host or host in hosts_seen:
                continue
            hosts_seen.add(host)
            d = by_domain.setdefault(
                host,
                {"domain": host, "answers": 0, "gap_answers": 0, "miss_answers": 0, "urls": Counter(),
                 "questions": set(), "engines": set(), "gap_q": Counter(), "miss_q": Counter()},
            )
            d["answers"] += 1
            d["gap_answers"] += int(gap)
            d["miss_answers"] += int(miss)
            if gap:
                d["gap_q"][a.question_id] += 1
            if miss:
                d["miss_q"][a.question_id] += 1
            d["urls"][s.url] += 1
            d["questions"].add(a.question_id)
            d["engines"].add(a.engine)
        for b in project.brands:
            for dom in b.domains:
                owner_of[dom] = b.name
    total = len(scored.answers) or 1
    out = []
    for host, d in by_domain.items():
        owner = next((owner_of[o] for o in owner_of if host == o or host.endswith("." + o)), None)
        out.append(
            {
                "domain": host,
                "answers": d["answers"],
                "share": d["answers"] / total,
                "gap_answers": d["gap_answers"],
                "owner": owner,
                "top_url": d["urls"].most_common(1)[0][0],
                "questions": sorted(d["questions"]),
                "gap_question": d["gap_q"].most_common(1)[0][0] if d["gap_q"] else None,
                "gap_questions": [q for q, _ in d["gap_q"].most_common()],
                "miss_answers": d["miss_answers"],
                "miss_questions": [q for q, _ in d["miss_q"].most_common()],
                "engines": sorted(d["engines"]),
            }
        )
    out.sort(key=lambda d: (-d["answers"], d["domain"]))
    return out


def _near_misses(scored: Scored, project: Project) -> list[dict]:
    focus = project.brand.name
    out = []
    for a, h in zip(scored.answers, scored.hits, strict=True):
        if h[focus].retrieved:
            urls = [s.url for s in a.retrieved
                    if any(source_host(s) == d or source_host(s).endswith("." + d)
                           for d in project.brand.domains)]
            out.append({"question": a.question_id, "engine": a.engine, "sample": a.sample,
                        "urls": urls[:3]})
    return out


def _answers(scored: Scored) -> list[dict]:
    out = []
    for a, h in zip(scored.answers, scored.hits, strict=True):
        out.append(
            {
                "question": a.question_id,
                "engine": a.engine,
                "sample": a.sample,
                "model": a.model,
                "text": a.text,
                "sources": [{"url": s.url, "title": s.title, "domain": source_host(s)}
                            for s in a.sources],
                "queries": a.search_queries,
                "hits": {b: {"mentioned": x.mentioned, "position": x.position, "cited": x.cited}
                         for b, x in h.items()},
            }
        )
    return out


def _changes(project: Project, before: Scored, after: Scored, engines: list[str],
             unprompted: dict, seed: int) -> dict:
    """Changes between two runs, like for like. Both runs are cut down to the tries they
    share: the same question and engine pairs, and within each pair the same try numbers.
    So a run that used fewer engines, or lost one to a limit part-way, doesn't look like a
    change in how often the brand is named. Each "all" comparison lists the engines it
    rests on."""
    out: dict = {}
    for e in [ALL, *engines]:
        out[e] = {}
        for i, b in enumerate(project.brands):
            row = {}
            for metric in ("mention", "citation"):
                was, now = _same_tries(
                    before.tries(b.name, metric, unprompted), after.tries(b.name, metric, unprompted),
                    lambda q, x, e=e: e == ALL or x == e,
                )
                ch = stats.change(
                    _by_question(was, lambda q, x: True),
                    _by_question(now, lambda q, x: True),
                    seed=seed * 13 + i,
                )
                row[metric] = ch.as_dict() if ch else None
                if ch and e == ALL:
                    used = {c[1] for c in was}
                    row[metric]["engines"] = [x for x in engines if x in used]
            out[e][b.name] = row
    return out


def _call_real_changes(focus: str, *tables: dict) -> dict:
    """A report compares every brand, metric and engine against two earlier runs, so some
    95% ranges leave out zero by luck alone. A change is called real only if it also passes
    a Benjamini-Hochberg check (5% false discoveries) within its family:

    - headline: the tracked brand, all engines together (named and cited, against each
      earlier run), the few comparisons the bottom line rests on;
    - breakdowns: everything else (each engine on its own, and every rival).

    Returns how many comparisons each family held."""
    families: dict[str, list[dict]] = {"headline": [], "breakdowns": []}
    for table in tables:
        for engine, brands in table.items():
            for brand, row in brands.items():
                family = "headline" if engine == ALL and brand == focus else "breakdowns"
                families[family] += [row[m] for m in ("mention", "citation") if row.get(m)]
    for found in families.values():
        passed = stats.benjamini_hochberg([c["p"] for c in found], q=FALSE_DISCOVERY_RATE)
        for c, ok in zip(found, passed, strict=True):
            c["real"] = bool(ok and c["clear_of_zero"])
    return {name: len(found) for name, found in families.items()}


def _day(iso: str) -> date:
    return datetime.fromisoformat(iso).date()


def _baseline(runs: list[Run], days: int = BASELINE_DAYS, slack: int = BASELINE_SLACK_DAYS) -> Run | None:
    """The earlier run closest to four weeks before the latest one, to line up with the 28-day
    windows that first-party tools report. It must sit 21 to 35 days back; None if no run does."""
    latest = _day(runs[-1].started_at)
    gap = {r.id: (latest - _day(r.started_at)).days for r in runs[:-1]}
    near = [r for r in runs[:-1] if abs(gap[r.id] - days) <= slack]
    return min(near, key=lambda r: abs(gap[r.id] - days)) if near else None


def build_report(project: Project, store: Store, include_answers: bool = True) -> dict:
    kept = {r.id: known_answers(project, store.answers(r.id)) for r in store.runs()}
    runs: list[Run] = [r for r in store.runs() if kept[r.id]]
    unprompted = unprompted_map(project)
    base = {
        "project": {
            "name": project.name,
            "description": project.description,
            "brand": {"name": project.brand.name, "terms": list(project.brand.terms),
                      "domains": list(project.brand.domains)},
            "rivals": [{"name": r.name, "terms": list(r.terms), "domains": list(r.domains)}
                       for r in project.rivals],
            "questions": [{"id": q.id, "text": q.text, "intent": q.intent,
                           "names_brand": project.brand.name not in unprompted[q.id]}
                          for q in project.questions],
            "samples": project.samples,
        },
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "runs": [],
    }
    if not runs:
        base["empty"] = True
        return base

    scored_runs = {r.id: Scored(project, kept[r.id]) for r in runs}
    base["runs"] = [
        {"id": r.id, "date": _date(r.started_at), "label": r.label, "samples": r.samples,
         "engines": scored_runs[r.id].engines(), "answers": len(scored_runs[r.id].answers),
         "missing": _missing(project, r, kept[r.id]),
         "questions": len(asked_questions(project, r)),
         "errors": len(known_answers(project, store.answers(r.id, include_errors=True)))
         - len(scored_runs[r.id].answers)}
        for r in runs
    ]
    latest = runs[-1]
    previous = runs[-2] if len(runs) > 1 else None
    s_latest = scored_runs[latest.id]
    found = s_latest.engines()
    engines = [e for e in project.engines if e in found] + [e for e in found if e not in project.engines]
    base["engines"] = engines
    base["latest_run"] = latest.id
    base["previous_run"] = previous.id if previous else None
    base["metrics"] = _metrics(s_latest, project, unprompted, seed=latest.id)

    # The "all engines" line means the engines of the latest run. A run that lacks one of
    # them has no point on that line (it would mix engines); extra engines it used are left out.
    history: dict = {e: {b.name: [] for b in project.brands} for e in [ALL, *engines]}
    skipped = []
    for r in runs:
        sc = scored_runs[r.id]
        for e in [ALL, *engines]:
            if e != ALL and e not in sc.engines():
                continue
            if e == ALL and not set(engines) <= set(sc.engines()):
                skipped.append({"run": r.id, "date": _date(r.started_at), "engines": sc.engines()})
                continue
            for i, b in enumerate(project.brands):
                # Same seeds and rounds as _metrics, so the latest point equals the headline.
                m = stats.rate(list(sc.groups(b.name, e, "mention", unprompted, tuple(engines)).values()),
                               seed=r.id + 31 * i)
                c = stats.rate(list(sc.groups(b.name, e, "citation", unprompted, tuple(engines)).values()),
                               seed=r.id + 31 * i + 7)
                history[e][b.name].append({"run": r.id, "date": _date(r.started_at),
                                           "mention": m.as_dict(), "citation": c.as_dict()})
    base["history"] = history
    base["history_skipped"] = skipped

    base["changes"] = _changes(project, scored_runs[previous.id], s_latest, engines,
                               unprompted, latest.id) if previous else {}
    baseline = _baseline(runs)
    base["baseline_run"] = baseline.id if baseline else None
    if baseline and baseline.id == previous.id:
        # The run before is the one about four weeks back: one comparison, not the same one twice.
        base["changes_baseline"] = base["changes"]
        base["comparisons"] = _call_real_changes(project.brand.name, base["changes"])
    else:
        base["changes_baseline"] = _changes(project, scored_runs[baseline.id], s_latest, engines,
                                            unprompted, latest.id + 1) if baseline else {}
        base["comparisons"] = _call_real_changes(project.brand.name, base["changes"],
                                                 base["changes_baseline"])
    base["matrix"] = _matrix(s_latest, project, unprompted)
    base["sources"] = _sources(s_latest, project, unprompted)
    base["near_misses"] = _near_misses(s_latest, project)
    base["firstparty"] = [s.as_dict() for s in firstparty.load_all(project)]
    if include_answers:
        base["answers"] = _answers(s_latest)
    return base
