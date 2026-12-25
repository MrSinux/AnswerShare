"""Command line: answershare init | check | run | report | memo | site | demo."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import resources
from pathlib import Path

from . import __version__
from .config import DEFAULT_PROJECT, ConfigError, command, load_project
from .engines import EngineUnavailable, make_engine
from .firstparty import load_all
from .memo import build_memo, engine_name, part_run, pm, short_run
from .report import build_report, known_answers
from .runner import asked_questions
from .runner import run as run_questions
from .store import Store, StoreError

STARTER = "templates/starter_project.toml"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _project(args):
    return load_project(args.project)


def _command(args, verb: str, rest: str = "") -> str:
    return command(args.project, verb, rest)


def _plain(text: str) -> str:
    """Windows pipes and files often get another code page than the reader expects, which turns
    these two signs into junk. Where the output isn't UTF-8, write them in plain letters."""
    if "utf" in (sys.stdout.encoding or "").lower():
        return text
    return text.replace("\u00b1", "+/-").replace("\u00b7", "-")


def _say(text: str = "") -> None:
    print(_plain(text))


def _starter_leftovers(project) -> list[str]:
    """What still reads the way `answershare init` wrote it. Asking that would waste a run."""
    with resources.as_file(resources.files("answershare").joinpath(STARTER)) as path:
        starter = load_project(path)
    left = [f'the project name "{project.name}"'] if project.name == starter.name else []
    if project.brand.name == starter.brand.name:
        left.append(f'the brand name "{project.brand.name}"')
    left += [f'the alias "{a}"' for a in project.brand.aliases if a in starter.brand.aliases]
    left += [f"the site {d}" for d in project.brand.domains if d in starter.brand.domains]
    left += [f'the rival "{r.name}"' for r in project.rivals if r.name in {x.name for x in starter.rivals}]
    left += [f'the question "{q.text}"' for q in project.questions
             if q.text in {x.text for x in starter.questions}]
    return left


def _leftovers_message(args, left: list[str]) -> str:
    return (f"{args.project} still holds the starter's example text: {', '.join(left)}. "
            "Open it in a text editor and put your own in first.")


def cmd_init(args) -> int:
    target = Path(args.project)
    if target.exists():
        print(f"{target} already exists; not overwriting it.")
        return 1
    text = resources.files("answershare").joinpath(STARTER)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    except OSError as e:
        return _write_error(target, e, "the project file")
    print(f"Wrote {target}. Open it in a text editor and put in your brand, rivals and questions.\n"
          f"Then run: {_command(args, 'check')}")
    return 0


def _engines(project, names):
    engines, problems = {}, {}
    for name in names:
        try:
            engine = make_engine(name, project.engine_options.get(name, {}))
            detail = engine.check()
            engines[name] = engine
            print(f"  {engine_name(name):7} ready: {detail}")
        except EngineUnavailable as e:
            problems[name] = str(e)
            print(f"  {engine_name(name):7} not ready: {e}")
    return engines, problems


def cmd_check(args) -> int:
    project = _project(args)
    print(f"{project.name}: {plural(len(project.questions), 'question')}, brand "
          f"{project.brand.name}, {plural(len(project.rivals), 'rival')}")
    _, problems = _engines(project, project.engines)
    ok = not problems
    for s in load_all(project):
        if s.error:
            ok = False
            print(f"  {s.name}: not readable: {s.error}")
        else:
            print(f"  {s.name}: read {Path(s.file).name}, data to {s.through}")
            if s.note:
                print(f"    {s.note}")
    left = _starter_leftovers(project)
    if left:
        ok = False
        print(_leftovers_message(args, left))
    return 0 if ok else 1


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def cmd_run(args) -> int:
    project = _project(args)
    left = _starter_leftovers(project)
    if left:
        return _usage_error(_leftovers_message(args, left))
    names = project.engines
    done: set = set()
    if args.engines is not None:
        names = tuple(dict.fromkeys(n.strip().lower() for n in args.engines.split(",") if n.strip()))
        if not names:
            return _usage_error("--engines names no engine. For example: --engines claude")
    if args.samples is not None and args.samples < 1:
        return _usage_error("--samples must be 1 or more.")
    samples = args.samples or project.samples
    questions = project.questions
    if args.questions is not None:
        wanted = [q.strip() for q in args.questions.split(",") if q.strip()]
        known = {q.id for q in project.questions}
        unknown = [q for q in wanted if q not in known]
        if unknown:
            return _usage_error(f"Unknown question id: {', '.join(unknown)}. "
                                f"The project file has: {', '.join(sorted(known))}")
        questions = tuple(project.question(q) for q in dict.fromkeys(wanted))
        if not questions:
            return _usage_error("--questions names no question. The project file has: "
                                f"{', '.join(sorted(known))}")
    if args.resume is not None:
        # A resumed run keeps the engines and tries it started with, so it fills the same grid.
        with Store(project.db_path) as store:
            try:
                original = store.run(args.resume)
                done = store.done_cells(args.resume)
            except KeyError:
                ids = [str(r.id) for r in store.runs()]
                return _usage_error(f"There is no run {args.resume} to resume. "
                                    f"Runs saved: {', '.join(ids) or 'none'}")
        if args.samples and args.samples != original.samples:
            return _usage_error(f"Run {args.resume} was started with {original.samples} tries per "
                                "question; leave out --samples to resume it.")
        extra = [n for n in names if n not in original.engines] if args.engines else []
        if extra:
            return _usage_error(f"Run {args.resume} didn't use {', '.join(extra)}; "
                                f"it used {', '.join(original.engines)}.")
        names = names if args.engines else original.engines
        samples = original.samples
        started_with = asked_questions(project, original)
        if not args.questions:
            questions = started_with
        elif [q for q in questions if q not in started_with]:
            return _usage_error(f"Run {args.resume} was started with these questions: "
                                f"{', '.join(q.id for q in started_with)}. Leave out --questions to "
                                "resume them all, or pick from that list.")
        if not questions:
            return _usage_error(f"None of the questions run {args.resume} asked are in the project "
                                "file any more, so there is nothing to resume.")
    # A resumed run only asks what is missing, so only that is counted.
    calls = {name: sum((q.id, name, s) not in done for q in questions for s in range(1, samples + 1))
             for name in names}
    if not any(calls.values()):
        if args.label:
            with Store(project.db_path) as store:
                store.set_label(args.resume, args.label)
            print(f"Run {args.resume} is now labelled \"{args.label}\".")
        print(f"Run {args.resume} already has every answer, so there is nothing to ask.")
        return 0
    print(f"{project.name}: {plural(len(questions), 'question')} x "
          f"{samples} {'try' if samples == 1 else 'tries'}"
          + (f", run {args.resume} resumed" if args.resume is not None else ""))
    engines, _ = _engines(project, names)
    if not engines:
        print("No engine is ready, so nothing was asked.")
        return 1
    for name in engines:
        cost = {"gemini": "billed to your Google Cloud project; Google counts each search the model "
                          "runs, which can be several a call, and the first 5,000 a month are free",
                "claude": "uses your Claude plan, $0 extra"}.get(name, "")
        print(f"  {engine_name(name)}: {plural(calls[name], 'call')} ({cost})")
    if not args.yes:
        try:
            reply = input("Go ahead? [y/N] ").strip().lower()
        except EOFError:  # no one to answer, e.g. run from a script
            print("\nNo answer to \"Go ahead?\", so nothing was asked. Add --yes to run without asking.")
            return 1
        if reply not in ("y", "yes"):
            print("Cancelled.")
            return 1
    with Store(project.db_path) as store:
        before = {r.id for r in store.runs()}
        try:
            run_id = run_questions(project, store, engines, samples=samples, questions=questions,
                                   label=args.label or "", resume_run_id=args.resume, log=_say)
        except KeyboardInterrupt:
            started = [r.id for r in store.runs() if r.id not in before]
            run_id = args.resume if args.resume is not None else (started[-1] if started else None)
            print("\nStopped.")
            if run_id is None:
                print("Nothing was asked.")
            else:
                _say_whats_missing(args, project, store, run_id)
            return 130
        have = _say_whats_missing(args, project, store, run_id)
    print(f"Run {run_id} saved to {project.db_path}")
    return 0 if have else 1


def _say_whats_missing(args, project, store, run_id: int) -> int:
    """After a run: if some tries have no answer, how many, and the command that fills them in.
    Returns how many answers the run holds."""
    original = store.run(run_id)
    wanted = {(q.id, e, s) for q in asked_questions(project, original) for e in original.engines
              for s in range(1, original.samples + 1)}
    have = len(wanted & store.done_cells(run_id))
    if have < len(wanted):
        print(f"Run {run_id} has {have} of {plural(len(wanted), 'answer')}. To ask only the rest, run: "
              f"{_command(args, 'run', f'--resume {run_id}')}")
    return have


def _no_runs(args, project) -> str:
    """Why there is nothing to show: no run yet, a run that got no answers, or question ids that
    have all been changed since."""
    first = _command(args, "run")
    with Store(project.db_path) as store:
        runs = store.runs()
        if not runs:
            return f"No runs yet. First run: {first}"
        held = {a.question_id for a in store.answers()}
    if not held:
        resume = _command(args, "run", f"--resume {runs[-1].id}")
        return f"Run {runs[-1].id} has no answers yet. To ask its questions, run: {resume}"
    return (f"The answers saved so far are for question ids that aren't in the project file any more: "
            f"{', '.join(sorted(held))}. Give a question its old id back to count them, or ask the new "
            f"ones: {first}")


def _write_error(path, e: OSError, what: str) -> int:
    path = Path(path)
    if isinstance(e, FileNotFoundError):
        why = f"the folder {path.parent} doesn't exist. Make it first, or pick another place"
    elif isinstance(e, IsADirectoryError) or path.is_dir():
        why = "that is a folder. Give a file name"
    elif isinstance(e, PermissionError):
        why = "it can't be written (open in another program, or no permission)"
    else:
        why = e.strerror or str(e)
    return _usage_error(f"Couldn't write {what} to {path}: {why}.")


def cmd_report(args) -> int:
    project = _project(args)
    with Store(project.db_path) as store:
        report = build_report(project, store, include_answers=False)
    if report.get("empty"):
        print(_no_runs(args, project))
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    brands = [project.brand.name, *[r.name for r in project.rivals]]
    run = report["runs"][-1]
    label = f" ({run['label']})" if run["label"] else ""
    _say(f"{project.name} · run of {run['date']}{label} · {plural(run['answers'], 'answer')}\n")
    width = max(len(b) for b in brands) + 2
    for e in ["all", *report["engines"]]:
        print(f"{engine_name(e)}")
        print(f"  {'brand':{width}} {'named':>17} {'site cited':>17} {'named first':>17}")
        for b in brands:
            m = report["metrics"][e][b]
            named, cited, first = (_plain(pm(m[k])) for k in ("mention", "citation", "top"))
            print(f"  {b:{width}} {named:>17} {cited:>17} {first:>17}")
        print()
    if run["missing"]:
        resume = _command(args, "run", f"--resume {run['id']}")
        print(f"{short_run(run, resume)}\n")
    if part_run(run, len(project.questions)):
        print(f"{part_run(run, len(project.questions))}\n")
    return 0


def cmd_memo(args) -> int:
    project = _project(args)
    with Store(project.db_path) as store:
        report = build_report(project, store, include_answers=False)
    if report.get("empty"):
        print(_no_runs(args, project))
        return 1
    memo = build_memo(report)
    if args.out:
        try:
            Path(args.out).write_text(memo, encoding="utf-8", newline="\n")
        except OSError as e:
            return _write_error(args.out, e, "the memo")
        print(f"Wrote {args.out}")
    else:
        sys.stdout.write(_plain(memo))
    return 0


def cmd_site(args) -> int:
    from .site import build_site

    project = _project(args)
    target = Path(args.out) if args.out else project.root / "dashboard"
    if target.exists() and not target.is_dir():
        return _usage_error(f"{target} is a file. --out needs a folder for the dashboard's files.")
    try:
        out = build_site(project, target, demo=args.demo)
    except OSError as e:
        return _write_error(e.filename or target, e, "the dashboard")
    with Store(project.db_path) as store:
        empty = not any(known_answers(project, store.answers(r.id)) for r in store.runs())
    if empty:
        print(f"{_no_runs(args, project)}\nUntil then the dashboard in {out} has nothing to show.")
        return 0
    print(f"Dashboard written to {out}. Open index.html in a browser.")
    return 0


def cmd_demo(args) -> int:
    from .demo import NotADemoFolder, build_demo
    from .site import build_site

    folder = Path(args.folder)
    print(f"Building the synthetic demo in {folder}")
    try:
        project = build_demo(folder)
    except NotADemoFolder as e:
        return _usage_error(str(e))
    with Store(project.db_path) as store:
        memo = build_memo(build_report(project, store, include_answers=False))
    (folder / "memo.md").write_text(memo, encoding="utf-8", newline="\n")
    if args.site:
        try:
            build_site(project, Path(args.site), demo=True)
        except OSError as e:
            return _write_error(e.filename or args.site, e, "the dashboard")
        print(f"Dashboard written to {Path(args.site)}")
    print(f"Memo written to {folder / 'memo.md'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="answershare",
        description="Track how often AI answer engines name and cite your brand.",
    )
    parser.add_argument("--version", action="version", version=f"answershare {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def with_project(p):
        p.add_argument("-p", "--project", default=DEFAULT_PROJECT,
                       help=f"project file (default {DEFAULT_PROJECT})")
        return p

    with_project(sub.add_parser("init", help="write a starter project file")).set_defaults(
        func=cmd_init)
    with_project(sub.add_parser("check", help="check engines are ready, without asking anything")
                 ).set_defaults(func=cmd_check)

    p = with_project(sub.add_parser("run", help="ask the questions and store the answers"))
    p.add_argument("--engines", help="comma-separated, e.g. gemini,claude")
    p.add_argument("--samples", type=int, help="tries per question and engine")
    p.add_argument("--questions", help="comma-separated question ids (default: all)")
    p.add_argument("--label", help="a note shown with the run in the report, memo and dashboard")
    p.add_argument("--resume", type=int, metavar="RUN_ID", help="fill in what a run missed")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    p.set_defaults(func=cmd_run)

    p = with_project(sub.add_parser("report", help="print the latest numbers"))
    p.add_argument("--json", action="store_true", help="print the full report as JSON")
    p.set_defaults(func=cmd_report)

    p = with_project(sub.add_parser("memo", help="write the 'what to do Monday' memo"))
    p.add_argument("-o", "--out", help="write to a file instead of the screen")
    p.set_defaults(func=cmd_memo)

    p = with_project(sub.add_parser("site", help="build the static dashboard"))
    p.add_argument("-o", "--out", help="output folder (default: dashboard, next to the project file)")
    p.add_argument("--demo", action="store_true", help="show the synthetic-data banner")
    p.set_defaults(func=cmd_site)

    p = sub.add_parser("demo", help="build the synthetic demo (no engines, no keys)")
    p.add_argument("folder", nargs="?", default="examples/demo")
    p.add_argument("--site", help="also build the dashboard into this folder")
    p.set_defaults(func=cmd_demo)

    # Names and paths can hold any character; don't crash when output goes to a file or pipe.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"Project file problem: {e}", file=sys.stderr)
        return 2
    except StoreError as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
