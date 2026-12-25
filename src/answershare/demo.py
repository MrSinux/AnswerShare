"""A fully synthetic demo: fictional brands, simulated answers, made-up first-party data.

Nothing here comes from a real engine, company or website (every domain ends in
.example, which is reserved for documentation). The simulation exists so the dashboard
and memo can be shown in public, and so the whole pipeline can be tested offline.

The story in the numbers: Ledgerline, a small payroll app, trails PayNest for five weeks.
On 23 Nov it publishes comparison pages and gets reviewed by an industry site. From the
next run, AI answers name and cite it more often, and its first-party AI numbers rise too.
"""

from __future__ import annotations

import csv
import math
import random
import shutil
from datetime import date, timedelta
from importlib import resources
from pathlib import Path

from .config import Project, load_project
from .models import Question, Reply, Source
from .runner import run as run_questions
from .store import Store

WEEKS = 8
LAST_RUN = date(2026, 12, 14)
CHANGE_DATE = date(2026, 11, 23)

BRAND_COPY = {
    "Ledgerline": "a payroll and HR app built for small teams, with statutory filings handled "
                  "automatically",
    "PayNest": "the most established option, with a large network of accountants who already "
               "know it",
    "Staffwell": "an all-in-one HR suite where payroll sits next to leave, claims and "
                 "performance reviews",
    "Tallyhand": "a low-cost payroll tool aimed at micro-businesses with a handful of staff",
    "Kopra HR": "a regional HR platform that is popular with fast-growing startups",
}

# Log-odds that each engine names each brand on a typical question, before the change.
BASE = {
    "gemini": {"Ledgerline": -1.1, "PayNest": 0.9, "Staffwell": 0.1, "Tallyhand": -0.6,
               "Kopra HR": -0.3},
    "claude": {"Ledgerline": -1.6, "PayNest": 0.7, "Staffwell": 0.4, "Tallyhand": -1.0,
               "Kopra HR": -0.5},
}
# How often an engine cites a brand's own site when it names the brand.
CITE = {
    "gemini": {"Ledgerline": 0.15, "PayNest": 0.45, "Staffwell": 0.35, "Tallyhand": 0.3,
               "Kopra HR": 0.3},
    "claude": {"Ledgerline": 0.10, "PayNest": 0.35, "Staffwell": 0.3, "Tallyhand": 0.2,
               "Kopra HR": 0.25},
}
PUBLISHERS = [
    ("hrtechreview.example", "/best-payroll-software-malaysia", "Best payroll software for SMEs"),
    ("smeplaybook.example", "/guides/running-payroll", "A small business guide to payroll"),
    ("founderforum.example", "/t/which-payroll-app-do-you-use", "Which payroll app do you use?"),
    ("payrollguide.example", "/epf-socso-eis-explained", "EPF, SOCSO and EIS explained"),
    ("startupstack.example", "/tools/hr-and-payroll", "The startup stack: HR and payroll"),
    ("dailyledger.example", "/sme-payroll-roundup", "SME payroll roundup"),
]
BRAND_PAGES = {
    "Ledgerline": ("ledgerline.example", "/compare/paynest", "Ledgerline vs PayNest"),
    "PayNest": ("paynest.example", "/pricing", "PayNest pricing"),
    "Staffwell": ("staffwell.example", "/payroll", "Staffwell Payroll"),
    "Tallyhand": ("tallyhand.example", "/", "Tallyhand: simple payroll"),
    "Kopra HR": ("kopra.example", "/payroll", "Kopra HR Payroll"),
}

INTROS = {
    "category": [
        "For a small business here, these are the names that come up most:",
        "There are a few solid choices, depending on your size and budget:",
        "Most small companies end up choosing between a handful of providers:",
    ],
    "problem": [
        "The simplest fix is to move payroll onto software that works out deductions for you. "
        "Options worth a look:",
        "Dedicated payroll software removes most manual errors. Popular choices include:",
    ],
    "comparison": [
        "Here is how the main options compare:",
        "Both are reasonable picks, but they suit different teams:",
    ],
    "brand": [
        "Here is a balanced view based on recent reviews:",
        "Reviews are generally positive, with a few caveats:",
    ],
}
NONE_NAMED = (
    "Most small businesses move from spreadsheets to dedicated payroll software. Look for "
    "automatic statutory deductions, digital payslips, leave tracking and a clear monthly price."
)


def run_dates(weeks: int = WEEKS, last: date = LAST_RUN) -> list[date]:
    return [last - timedelta(weeks=weeks - 1 - i) for i in range(weeks)]


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


class SimulatedEngine:
    """Stands in for a real engine in the demo and in tests. Deterministic for a seed."""

    def __init__(self, name: str, project: Project, run_date: date, seed: int = 2026):
        self.name = name
        self.model = f"simulated-{name}"
        self.min_interval_s = 0.0
        self.project = project
        self.run_date = run_date
        self.rng = random.Random(f"{seed}-{name}-{run_date.isoformat()}")
        # Fixed per-question effects, the same every week: some questions favour a brand.
        qrng = random.Random(f"{seed}-questions-{name}")
        self.q_effect = {
            (q.id, b.name): qrng.gauss(0, 1.1) for q in project.questions for b in project.brands
        }

    def check(self) -> str:
        return "simulated (demo only)"

    def _lift(self) -> float:
        days = (self.run_date - CHANGE_DATE).days
        if days <= 0:
            return 0.0
        return min(1.0, 0.45 + days / 30)

    def ask(self, question: Question) -> Reply:
        rng = self.rng
        named_in_q = {b.name for b in self.project.brands
                      if any(t.lower() in question.text.lower() for t in b.terms)}
        scores = {}
        for b in self.project.brands:
            logit = BASE[self.name][b.name] + self.q_effect[(question.id, b.name)]
            if b.name == "Ledgerline":
                logit += 1.6 * self._lift()
            if b.name in named_in_q:
                logit = 4.0
            if rng.random() < _sigmoid(logit):
                scores[b.name] = logit + rng.gauss(0, 0.8)
        order = sorted(scores, key=scores.get, reverse=True)[:4]

        sources: list[Source] = []
        weights = [6, 4, 3, 3, 2, 2]
        k = rng.randint(3, 5)
        picked = set()
        while len(picked) < k:
            picked.add(rng.choices(range(len(PUBLISHERS)), weights=weights)[0])
        for i in sorted(picked):
            dom, path, title = PUBLISHERS[i]
            sources.append(Source(url=f"https://{dom}{path}", title=title, domain=dom))
        for b in order:
            p = CITE[self.name][b]
            if b == "Ledgerline":
                p += 0.35 * self._lift()
            if rng.random() < p:
                dom, path, title = BRAND_PAGES[b]
                sources.insert(rng.randint(0, len(sources)), Source(f"https://{dom}{path}", title, dom))

        retrieved: list[Source] = []
        if self.name == "claude":
            retrieved = list(sources)
            dom, path, title = BRAND_PAGES["Ledgerline"]
            cited_focus = any(s.domain == dom for s in sources)
            if not cited_focus and rng.random() < 0.25 + 0.2 * self._lift():
                retrieved.append(Source(f"https://{dom}{path}", title, dom))

        text = self._text(question, order, sources)
        return Reply(text=text, model=self.model, sources=sources, retrieved=retrieved,
                     search_queries=[question.text.lower().rstrip("?")])

    def _text(self, question: Question, order: list[str], sources: list[Source]) -> str:
        rng = self.rng
        if not order:
            body = NONE_NAMED
        else:
            intro = rng.choice(INTROS.get(question.intent, INTROS["category"]))
            if self.name == "gemini":
                items = [f"* **{b}**: {BRAND_COPY[b]}." for b in order]
                body = intro + "\n\n" + "\n".join(items)
            else:
                parts = [f"{b} is {BRAND_COPY[b]}." for b in order]
                body = intro + " " + " ".join(parts)
            body += "\n\nCheck current pricing on each provider's site before you decide."
        if self.name == "claude" and sources:
            links = "\n".join(f"- [{s.title}]({s.url})" for s in sources)
            body += f"\n\nSources:\n{links}"
        return body


def _write_firstparty(folder: Path, seed: int = 2026) -> None:
    rng = random.Random(f"{seed}-firstparty")
    folder.mkdir(parents=True, exist_ok=True)
    start = date(2026, 9, 1)
    end = LAST_RUN - timedelta(days=1)
    bing, gsc = [], []
    d = start
    while d <= end:
        after = (d - CHANGE_DATE).days
        lift = 0.0 if after <= 0 else min(1.0, after / 21)
        bing_mu = 1.4 + 1.6 * lift + (0.4 if d.weekday() < 5 else -0.3)
        gsc_mu = 22 + 18 * lift + (6 if d.weekday() < 5 else -5)
        cites = max(0, round(rng.gauss(bing_mu, 1.1)))
        bing.append((d.isoformat(), cites, min(cites, max(0, round(cites * 0.7)))))
        gsc.append((d.isoformat(), max(0, round(rng.gauss(gsc_mu, 5)))))
        d += timedelta(days=1)
    with open(folder / "bing-ai-daily.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Citations", "Unique cited pages"])
        w.writerows(bing)
    with open(folder / "gsc-ai-impressions-daily.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "AI impressions"])
        w.writerows(gsc)
    with open(folder / "ga4-ai-sessions.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Run date", "AI assistant sessions 28d"])
        for rd in run_dates():
            after = (rd - CHANGE_DATE).days
            lift = 0.0 if after <= 0 else min(1.0, after / 21)
            w.writerow([rd.isoformat(), round(9 + 11 * lift + rng.gauss(0, 1.5))])


class NotADemoFolder(Exception):
    """The demo was pointed at a folder that holds something else."""


def build_demo(folder: Path, log=print) -> Project:
    """Create (or recreate) the demo project's data from scratch."""
    folder = Path(folder)
    project_file = folder / "project.toml"
    template = resources.files("answershare").joinpath("templates/demo_project.toml").read_text(
        encoding="utf-8")
    # The demo deletes and rewrites its data, so it only works in its own folder.
    if project_file.exists():
        if project_file.read_text(encoding="utf-8") != template:
            raise NotADemoFolder(f"{folder} holds a project that isn't the demo, so nothing was "
                                 "changed. Give the demo an empty or new folder.")
    elif folder.exists() and not folder.is_dir():
        raise NotADemoFolder(f"{folder} is a file. Give the demo an empty or new folder.")
    elif folder.exists() and any(folder.iterdir()):
        raise NotADemoFolder(f"{folder} isn't empty, so nothing was changed. "
                             "Give the demo an empty or new folder.")
    folder.mkdir(parents=True, exist_ok=True)
    if not project_file.exists():
        project_file.write_text(template, encoding="utf-8", newline="\n")
    _write_firstparty(folder / "firstparty")
    project = load_project(project_file)
    if project.data_dir.exists():
        shutil.rmtree(project.data_dir)
    with Store(project.db_path) as store:
        for rd in run_dates():
            engines = {e: SimulatedEngine(e, project, rd) for e in ("gemini", "claude")}
            stamp = f"{rd.isoformat()}T01:00:00+00:00"
            run_questions(project, store, engines, label="simulated", started_at=stamp,
                          clock=lambda s=stamp: s, sleep=lambda _s: None, log=lambda _m: None)
            log(f"  simulated run {rd.isoformat()}")
    return project
