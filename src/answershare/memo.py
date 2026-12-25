"""The "what to do Monday" memo: a short, plain-English brief built from the report.

Written by rules, not by AI, so every sentence traces back to a number in the report.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import date

from .firstparty import SNAPSHOT_GAP

STALE_DAYS = 14  # first-party data ending further than this from the latest run isn't compared

ENGINE_NAMES = {"all": "All engines", "gemini": "Gemini", "claude": "Claude"}
INTENT_NAMES = {"category": "category", "problem": "problem", "comparison": "comparison",
                "brand": "brand"}


def engine_name(e: str) -> str:
    return ENGINE_NAMES.get(e, e.title())


def whole(v: float) -> int:
    """Round half up, the way the dashboard's Math.round does, so both show the same number."""
    return math.floor(v + 0.5)


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{whole(x * 100)}%"


def pm(rate: dict) -> str:
    """A share with half the width of its 95% range, like "48% (±15)" for 35% to 65%. Where that
    would reach below 0% or above 100%, the range itself: "13% (0% to 30%)". With no answer to
    count, "n/a"."""
    if rate["rate"] is None:
        return "n/a"
    share, half = whole(rate["rate"] * 100), whole((rate["hi"] - rate["lo"]) * 50)
    if share - half < 0 or share + half > 100:
        return f"{share}% ({pct(rate['lo'])} to {pct(rate['hi'])})"
    return f"{share}% (±{half})"


def engine_list(names: list[str]) -> str:
    return " and ".join(engine_name(x) for x in names)


def points(x: float) -> str:
    v = x * 100
    return f"{v:+.1f}" if abs(v) < 1 else f"{whole(v):+d}"


def answers(n: int) -> str:
    return f"{n} answer" + ("" if n == 1 else "s")


def times(n: int, word: str = "try", words: str = "tries") -> str:
    return f"{n} {word if n == 1 else words}"


def run_day(run: dict, runs: list[dict]) -> str:
    """The date of a run, with its label or number when another run is from the same day."""
    if sum(r["date"] == run["date"] for r in runs) < 2:
        return run["date"]
    return f"{run['date']} ({run.get('label') or 'run ' + str(run['id'])})"


def part_run(run: dict, in_file: int) -> str:
    """Says so when a run asked only some of the questions in the project file."""
    if run.get("questions", in_file) >= in_file:
        return ""
    alone = "that one" if run["questions"] == 1 else "those"
    return (f"This run asked {run['questions']} of the {in_file} questions in the project file, so its "
            f"numbers rest on {alone} alone.")


def short_run(run: dict, command: str = "") -> str:
    """Which engines answered less than they were asked, what that does to the totals, and how to
    fill it in. The memo and dashboard get passed around, so they don't hold the project's path."""
    said = " and ".join(f"{engine_name(e)} answered {k} of {n} tries"
                        for e, (k, n) in run["missing"].items())
    pooled = (" An engine that answered less counts for less in the figures for all engines together."
              if len(run["engines"]) > 1 or len(run["missing"]) > 1 else "")
    rest = (f"To ask only the rest, run: {command}" if command
            else "`uv run answershare report`, with the same `-p` if you use one, prints the command "
                 "that asks the rest.")
    return f"This run isn't complete: {said}.{pooled} {rest}"


def _top_rival(metrics: dict, rivals: list[str]) -> tuple[str, dict] | None:
    rivals = [r for r in rivals if metrics[r]["mention"]["n"]]
    if not rivals:
        return None
    name = max(rivals, key=lambda r: metrics[r]["mention"]["rate"])
    return name, metrics[name]


def _named(rival: tuple[str, dict] | None) -> bool:
    return bool(rival) and rival[1]["mention"]["rate"] > 0


def _direction(change: dict | None) -> str:
    if not change:
        return "unknown"
    if change["real"]:
        return "up" if change["diff"] > 0 else "down"
    return "flat"


def build_memo(report: dict, max_actions: int = 6) -> str:
    p = report["project"]
    if report.get("empty") or not report.get("runs"):
        return f"# AnswerShare memo: {p['name']}\n\nNo runs yet. Run `uv run answershare run` first.\n"
    tries = report["runs"][-1].get("samples") or p["samples"]  # this run's, not the file's
    brand = p["brand"]["name"]
    rivals = [r["name"] for r in p["rivals"]]

    runs = report["runs"]
    latest = runs[-1]
    prev = runs[-2] if len(runs) > 1 else None
    engines = report["engines"]
    metrics = report["metrics"]
    changes = report.get("changes") or {}
    questions = {q["id"]: q for q in p["questions"]}
    lines: list[str] = []

    # Bottom line ---------------------------------------------------------
    base_run = next((r for r in runs if r["id"] == report.get("baseline_run")), None)
    if base_run and prev and base_run["id"] == prev["id"]:
        base_run = None  # the run before is the four-week comparison; say it once
    trend = (report.get("changes_baseline") or {}) if base_run else {}

    def partial(c: dict) -> list[str] | None:
        """The engines an all-engines comparison rests on, when that isn't every engine in
        this run (the earlier run used fewer, or lost one part-way)."""
        used = c.get("engines") or engines
        return used if set(used) != set(engines) else None
    allm = metrics["all"][brand]
    rival = _top_rival(metrics["all"], rivals)

    def headline_move(metric: str) -> tuple[str, dict | None, dict | None]:
        move, since, ch = "unknown", None, None
        for chg, run in ((trend, base_run), (changes, prev)):
            d = _direction((chg.get("all") or {}).get(brand, {}).get(metric))
            if run and d in ("up", "down"):
                return d, run, chg["all"][brand][metric]
            if run and move == "unknown":
                move = d
        return move, since, ch

    move, since, ch = headline_move("mention")
    c_move, c_since, c_ch = headline_move("citation")
    if move in ("up", "down"):
        word = "more" if move == "up" else "less"
        who = f"{engine_list(partial(ch))}'s answers" if partial(ch) else "AI answers"
        bottom = (f"{who} name {brand} {word} often: {pct(ch['before'])} of answers on "
                  f"{run_day(since, runs)}, {pct(ch['after'])} now. That's bigger than the noise.")
        if partial(ch):
            bottom += (f" (Only {engine_list(partial(ch))} can be compared with that run; across "
                       f"this run's engines {brand} is named in {pm(allm['mention'])}.)")
        if _named(rival):
            bottom += f" {rival[0]} is still named in {pm(rival[1]['mention'])}."
    elif not allm["mention"]["n"]:
        bottom = (f"Every question answered in this run names {brand}, so there is nothing to count yet: "
                  f"an answer about {brand} always names it. Ask at least one question that leaves "
                  f"{brand} out.")
    else:
        bottom = f"AI answers name {brand} in {pm(allm['mention'])} of answers"
        if _named(rival):
            bottom += f", against {pm(rival[1]['mention'])} for {rival[0]}"
        elif rival:
            bottom += ", and name none of your tracked rivals"
            bottom += "" if allm["mention"]["k"] else " either"
        bottom += "." if move == "unknown" else ", with no change beyond the noise."
    if c_move in ("up", "down"):
        word = "more" if c_move == "up" else "less"
        lead = "Its site is also" if move == c_move else "But they"
        verb = "cited" if move == c_move else "cite its site"
        only = f" ({engine_list(partial(c_ch))} only, the rest can't be compared)" if partial(c_ch) else ""
        bottom += (f" {lead} {verb} {word} often: {pct(c_ch['before'])} of answers on "
                   f"{run_day(c_since, runs)}, {pct(c_ch['after'])} now{only}, which is bigger than the "
                   "noise.")
    label = f" ({latest['label']})" if latest.get("label") else ""
    lines += [f"# AnswerShare memo: {p['name']}", "",
              f"Run of {latest['date']}{label} · {answers(latest['answers'])} · "
              f"{', '.join(engine_name(e) for e in engines)}", "",
              f"**Bottom line:** {bottom}", ""]
    if latest.get("missing"):
        lines += [short_run(latest), ""]
    if part_run(latest, len(questions)):
        lines += [part_run(latest, len(questions)), ""]

    # Where you stand -----------------------------------------------------
    lines += ["## Where you stand", "",
              f"| Engine | {brand} named | Top rival named | {brand}'s site cited |",
              "|---|---|---|---|"]
    for e in ["all", *engines]:
        m = metrics[e]
        r = _top_rival(m, rivals)
        if not r or not m[brand]["mention"]["n"]:
            rival_cell = "n/a"  # no rivals, or nothing of yours to set them against
        else:
            rival_cell = f"{r[0]} {pm(r[1]['mention'])}" if _named(r) else "none named"
        lines.append(f"| {engine_name(e)} | {pm(m[brand]['mention'])} | {rival_cell} | "
                     f"{pm(m[brand]['citation'])} |")
    fair, asked = metrics["all"][brand]["questions"], metrics["all"][brand]["asked"]
    lines += ["", f"Counted over the {fair} of {asked} questions that don't name "
              f"{brand}. Ranges are 95%.", ""]

    # What changed --------------------------------------------------------
    def change_lines(chg: dict, since: dict) -> list[str]:
        real, noise = [], []
        for e in ["all", *engines]:
            for b in [brand, *rivals]:
                for metric in ("mention", "citation"):
                    c = (chg.get(e) or {}).get(b, {}).get(metric)
                    if not c:
                        continue
                    together = (chg.get("all") or {}).get(b, {}).get(metric) or {}
                    used = together.get("engines") or engines
                    if e != "all" and used == [e]:
                        continue  # the all-engines line rests on this engine alone; say it once
                    verb = {"mention": "name", "citation": "cite the site of"}[metric]
                    if e == "all" and len(used) > 1:
                        who = engine_list(used) + " together"
                    else:
                        who = engine_name(used[0] if e == "all" else e)
                        verb = {"mention": "names", "citation": "cites the site of"}[metric]
                    text = (f"{who} {verb} {b}: {pct(c['before'])} to {pct(c['after'])} "
                            f"(95% range {points(c['lo'])} to {points(c['hi'])} points)")
                    if not c["real"] and c.get("clear_of_zero"):
                        text += (". Its range leaves out zero, but it doesn't pass the check across "
                                 "its group of comparisons")
                    if c["real"]:
                        real.append((abs(c["diff"]), text))
                    elif pct(c["before"]) != pct(c["after"]):
                        noise.append((abs(c["diff"]), text))
        out = [f"**Since {run_day(since, runs)}**", ""]
        compared = {b for brands in chg.values() for b, row in brands.items() if any(row.values())}
        if brand not in compared:
            out.append(f"- {brand} can't be compared: no question that leaves it out was put to the same "
                       "engine in both runs.")
        out += [f"- **Real:** {t}." for _, t in sorted(real, reverse=True)[:5]]
        if compared and not real:
            out.append("- Nothing moved beyond the noise." if brand in compared else
                       "- None of your rivals moved beyond the noise.")
        if noise:
            out.append(f"- Biggest move not called real (don't act on it yet): "
                       f"{sorted(noise, reverse=True)[0][1]}.")
        return [*out, ""]

    if prev:
        lines += ["## What changed", ""]
        if base_run:
            lines += change_lines(trend, base_run)
        lines += change_lines(changes, prev)

    # Actions -------------------------------------------------------------
    actions: list[str] = []
    if not allm["mention"]["n"]:
        actions.append(
            "**Ask the questions that leave you out.** Your project file has some this run didn't ask."
            if any(not q["names_brand"] for q in questions.values()) else
            f"**Add a question that leaves {brand} out.** Write it the way a customer who has never heard "
            "of you would ask it.")
    others = [s for s in report["sources"] if not s["owner"]]
    picks = [(s, s["gap_answers"], s.get("gap_questions") or [], f"that named a rival but not {brand}")
             for s in sorted((s for s in others if s["gap_answers"] > 0),
                             key=lambda s: (-s["gap_answers"], -s["answers"]))[:2]]
    if not picks:
        # No tracked rival was named anywhere, so there are no rival gaps: fall back to the
        # sources cited in answers that left you out.
        picks = [(s, s["miss_answers"], s.get("miss_questions") or [], f"that didn't name {brand}")
                 for s in sorted((s for s in others if s.get("miss_answers", 0) > 0),
                                 key=lambda s: (-s["miss_answers"], -s["answers"]))[:2]]
    used_q: set[str] = set()
    for s, n, qids, why in picks:
        qid = next((q for q in qids if q not in used_q), qids[0] if qids else s["questions"][0])
        used_q.add(qid)
        q = questions.get(qid, {}).get("text", "")
        actions.append(
            f"**Get onto {s['domain']}.** AI cited it in {answers(n)} {why} "
            f"(for example \"{q}\"). Most-cited page: {s['top_url']}"
        )

    gaps = []
    for row in report["matrix"]:
        if row["names_brand"]:
            continue
        k = sum(c["k"] for c in row["engines"].values())
        n = sum(c["n"] for c in row["engines"].values())
        rv = sum(sum(c["rivals"].values()) for c in row["engines"].values())
        if n and k == 0:
            named = sorted({r for c in row["engines"].values() for r in c["rivals"]})
            gaps.append((rv, n, row, named))
    # Questions where rivals are named and you never are come first; then ones nobody wins.
    for _, n, row, named in sorted(gaps, key=lambda g: -g[0])[:2]:
        kind = INTENT_NAMES.get(row["intent"], row["intent"])
        why = (f"AI named {', '.join(named)} for this {kind} question and never {brand}." if named
               else f"No engine named {brand} for this {kind} question in {times(n)}.")
        actions.append(
            f"**Answer \"{row['text']}\" on your site.** {why} "
            f"A clear page that answers it directly gives engines something to cite."
        )

    # Questions about the brand itself where the engines never cite its own site.
    site = p["brand"]["domains"][0] if p["brand"]["domains"] else None
    unfound = []
    for row in report["matrix"]:
        if not row["names_brand"]:
            continue
        n = sum(c["n"] for c in row["engines"].values())
        if n and site and sum(c.get("cited", 0) for c in row["engines"].values()) == 0:
            unfound.append((n, row))
    if unfound:
        n, row = unfound[0]
        who = " or ".join(engine_name(e) for e in row["engines"])
        rest = len(unfound) - 1
        more = (f" The same goes for {rest} other {'question' if rest == 1 else 'questions'} "
                f"about {brand}.") if rest else ""
        actions.append(
            f"**Get {site} cited when people ask about {brand}.** In {times(n)} at \"{row['text']}\", "
            f"{who} never listed {site} as a source.{more} A page on {site} that answers this "
            f"plainly, and that search engines have indexed, gives them your own words to cite."
        )

    close = []
    for row in report["matrix"]:
        if row["names_brand"]:
            continue
        for e, c in row["engines"].items():
            if c["stability"] == "sometimes":
                close.append((c["k"] / c["n"], row, e, c))
    for _, row, e, c in sorted(close, key=lambda x: -x[0])[:1]:
        actions.append(
            f"**Make \"{row['text']}\" a sure thing.** {engine_name(e)} names {brand} in "
            f"{c['k']} of {times(c['n'])}. You're close; strengthen the page it should cite."
        )

    misses = report.get("near_misses") or []
    if misses:
        # The page that came up most often in an engine's search without being cited, for one question.
        groups = Counter((m["engine"], m["question"], m["urls"][0] if m["urls"] else "") for m in misses)
        (e, qid, url), n = groups.most_common(1)[0]
        q = questions.get(qid, {}).get("text", qid)
        tried = next((r["engines"][e]["n"] for r in report["matrix"]
                      if r["id"] == qid and e in r["engines"]), tries)
        more = len(misses) - n
        extra = (f" {brand}'s pages came up and weren't cited {more} more "
                 f"{'time' if more == 1 else 'times'} in this run.") if more else ""
        actions.append(
            f"**{url or f'A {brand} page'} came up in {engine_name(e)}'s search but wasn't cited** for "
            f"\"{q}\" in {n} of {times(tried)}. Make its title and first lines answer that question.{extra}"
        )

    lines += ["## Do this Monday", ""]
    if actions:
        lines += [f"{i}. {a}" for i, a in enumerate(actions[:max_actions], 1)]
    else:
        lines.append("Nothing urgent. Keep the pages engines already cite up to date.")
    lines.append("")

    # First-party check --------------------------------------------------
    checks = firstparty_verdicts(report)
    if checks:
        lines += ["## Does your own data agree?", ""]
        for c in checks:
            if c["code"] == "error":
                lines.append(f"- **{c['name']}:** couldn't read the file. {c['error']}")
                continue
            detail = f"{c['last']:,.0f} in the {c['window']}"
            if c["change"] is not None and c["code"] != "stale":
                detail += f", {whole(c['change'] * 100):+d}% on {c['versus']}"
            lines.append(f"- **{c['name']}:** {detail}. {c['verdict']}")
        lines.append("")

    made = report.get("comparisons") or {}
    groups = (f"Your brand's {made['headline']} headline comparisons (all engines together) are checked "
              f"as one group, and the {made['breakdowns']} breakdowns (each engine, each rival) as "
              "another. ") if made.get("headline") else ""
    lines += [
        "## How to read this", "",
        f"Each question was asked {tries} {'time' if tries == 1 else 'times'} per engine, because AI "
        "answers change from one try to the next. \"Named\" means the answer's text names the brand; "
        "\"cited\" means the engine listed the brand's site as a source. A change is called real only "
        "when its 95% range leaves out zero and it passes a Benjamini-Hochberg check, because "
        f"with many comparisons a few ranges leave out zero by luck. {groups}"
        "Counting is done by fixed rules, not by AI.",
        "",
    ]
    return "\n".join(lines)


def _window(s: dict) -> str:
    """The period the first-party number covers, with the day its data ends."""
    if s["kind"] == "daily":
        return f"28 days to {s['through']}"
    return f"latest export ({s['through']})"


def _stale(s: dict, report: dict) -> str | None:
    """Why this series can't be set against the probes, if its data ends far from the latest run."""
    runs = report.get("runs") or []
    if not runs or not s.get("through"):
        return None
    run_day = runs[-1]["date"]
    try:
        gap = (date.fromisoformat(run_day) - date.fromisoformat(s["through"])).days
    except ValueError:
        return None
    if gap > STALE_DAYS:
        return (f"This data ends {gap} days before the latest run ({run_day}), so it isn't compared "
                "with the probes. Export it again.")
    if gap < -STALE_DAYS:
        return (f"This data ends {-gap} days after the latest run ({run_day}), so it isn't compared "
                "with the probes. Run the questions again.")
    return None


def _export_gap(s: dict) -> int | None:
    """Days between the two exports compared, for a series of 28-day totals."""
    if s["kind"] != "snapshot" or not s.get("previous_through"):
        return None
    return (date.fromisoformat(s["through"]) - date.fromisoformat(s["previous_through"])).days


def _versus(s: dict) -> str:
    """What the first-party change is measured against, in words."""
    if s["kind"] == "daily":
        return "the 28 days before"
    prev = s.get("previous_through")
    return f"the {prev} export" if prev else "the export before"


def _probe_direction(named: dict | None, cited: dict | None) -> str:
    """Up or down if either measure moved for real (and they don't disagree)."""
    moves = {_direction(named), _direction(cited)}
    if moves == {"unknown"}:
        return "unknown"
    real = moves & {"up", "down"}
    if len(real) == 1:
        return real.pop()
    return "mixed" if real else "flat"


def firstparty_verdicts(report: dict) -> list[dict]:
    """Compare each first-party series with the probes over the same four weeks."""
    if report.get("empty"):
        return []
    brand = report["project"]["brand"]["name"]
    # Only a run about four weeks back lines up with 28-day first-party windows; with no such
    # run there is no verdict, rather than one against a run days or months away.
    compare = report.get("changes_baseline") or {}
    out = []
    for s in report.get("firstparty", []):
        if s.get("error"):
            out.append({"name": s["name"], "kind": s["kind"], "code": "error", "error": s["error"],
                        "verdict": f"Couldn't read it: {s['error']}"})
            continue
        hint = s["engine_hint"] if s["engine_hint"] in compare else "all"
        row = (compare.get(hint) or {}).get(brand, {})
        probe = _probe_direction(row.get("mention"), row.get("citation"))
        probes = "the probes" if hint == "all" else f"the {engine_name(hint)} probes"
        if s["change"] is None:
            own = "flat" if s["previous"] == s["last"] and s["previous"] is not None else "unknown"
        elif s["change"] > 0.10:
            own = "up"
        elif s["change"] < -0.10:
            own = "down"
        else:
            own = "flat"
        stale = _stale(s, report)
        gap = _export_gap(s)
        if stale:
            code, verdict = "stale", stale
        elif s["engine_hint"] and s["engine_hint"] not in report["engines"]:
            code = "unknown"
            verdict = (f"This lines up with {engine_name(s['engine_hint'])}, which gave no answers in the "
                       "latest run, so it isn't set against the probes.")
        elif gap is not None and not SNAPSHOT_GAP[0] <= gap <= SNAPSHOT_GAP[1]:
            code = "unknown"
            verdict = (f"The export before is {gap} {'day' if gap == 1 else 'days'} older, not about four "
                       "weeks, so this isn't set against the probes.")
        elif probe == "unknown" or own == "unknown":
            code = "unknown"
            if own == "unknown":
                verdict = "Not enough of your own data to compare yet."
            elif len(report.get("runs", [])) < 2:
                verdict = ("This can be set against the probes once there is a run 21 to 35 days after "
                           "this one.")
            elif not report.get("baseline_run"):
                verdict = ("No run sits about four weeks before the latest one (21 to 35 days back), "
                           "so this isn't set against the probes yet.")
            else:
                verdict = "Can't compare yet."
        elif probe == own:
            code, verdict = "agree", f"Agrees with {probes} ({own})."
        elif probe == "flat":
            code = "early"
            verdict = (f"Your data is {own}; {probes} show no change "
                       "beyond the noise yet.")
        else:
            code = "differ"
            verdict = f"Probes say {probe}, your data says {own}. Worth a look before acting."
        out.append({
            "name": s["name"],
            "kind": s["kind"],
            "window": _window(s),
            "versus": _versus(s),
            "last": s["last"],
            "previous": s["previous"],
            "change": s["change"],
            "through": s["through"],
            "points": s["points"],
            "engine": hint,
            "own": own,
            "probe": probe,
            "code": code,
            "verdict": verdict,
        })
    return out
