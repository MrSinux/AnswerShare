<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/hero-dark.png">
    <img src="docs/hero.png" width="100%" alt="AnswerShare: is AI naming you, or your rivals? Next to the headline, the demo dashboard shows that 48% (plus or minus 15 points) of AI answers name Ledgerline, 18 points more than on 16 November but not beyond the noise, while the share of answers citing its site rose 23 points, a real change. In front, Claude's second try at 'How can I automate monthly payroll for my small business?', which names Ledgerline and cites its site, with three dots for three tries.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/MrSinux/AnswerShare/actions/workflows/ci.yml"><img src="https://github.com/MrSinux/AnswerShare/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11 or newer">
  <img src="https://img.shields.io/badge/extra%20cost%20with%20Claude-%240-brightgreen" alt="Extra cost with Claude: $0">
</p>

<p align="center"><a href="https://mrsinux.github.io/AnswerShare/"><b>Open the live demo</b></a> · fictional brands, simulated answers, no sign-up</p>

**AnswerShare** tracks how often AI answer engines name your brand and cite your site when people ask the questions your customers ask.\
It asks every question **three times per engine**, because AI answers change from one try to the next, and puts a **95% range** on every number, so a real change can be told apart from noise.\
It probes **Claude** (with web search, through Claude Code on your own plan) and **Gemini** (with Google Search). With Claude alone it costs **$0** beyond a Claude plan you already have; Gemini's searches need billing on your Google Cloud project.\
It checks itself against what your site already records: **Bing Copilot citations**, **Search Console AI impressions** and **GA4 visits from AI assistants**.\
Each run ends in a one-page dashboard and a **"what to do Monday" memo**. Both are built by fixed rules, not by AI, so every sentence traces back to a count.

## Why this matters

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/ten-links-dark.png">
    <img src="docs/ten-links.png" width="100%" alt="An illustration with the demo's fictional brands. Left, a search page: ten links for 'best payroll software for a small business', with Ledgerline's site at rank 4, still on page one. Right, an AI answer to the same question that names PayNest, Staffwell and Tallyhand but not Ledgerline; asked three times, it names Ledgerline in one try out of three.">
  </picture>
</p>

Search gave people ten links, and SEO measured where you ranked among them. An AI assistant gives one answer, and you are either in it or not.
Rank trackers can't see that. AnswerShare measures **share of answers**: of the answers to your customers' questions, how many name you, how many cite your site, and how many name you first.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/how-it-works-dark.png">
    <img src="docs/how-it-works.png" width="100%" alt="How a run works, in five steps. 1, write the questions customers ask (category, problem, comparison). 2, ask each engine three times: Gemini 3.5 Flash-Lite with Google Search (billing on), and Claude through Claude Code with web search on your plan. 3, keep every raw answer in SQLite. 4, count by fixed rules: named, site cited, named first, only on questions that don't already name you. 5, a 95% range on every rate; a change is real only when its range leaves out zero and it passes a Benjamini-Hochberg check across all the run's comparisons. Below: your own data (Bing Copilot citations, Google AI impressions, GA4 visits from AI assistants, read only) feeds the outputs: a dashboard, a Monday memo and a check of whether your data agrees.">
  </picture>
</p>

1. **Write the questions.** One project file lists your brand, a few rivals and the questions customers really ask, each tagged as a category, problem, comparison or brand question.
2. **Ask each engine three times.** `answershare run` sends every question to Gemini as it is, and to Claude with a short neutral instruction in place of Claude Code's coding prompt, each time in a fresh session with no history. The tries go round the whole question list, rather than asking one question three times in a row.
3. **Keep every answer.** The full text, the sources each engine listed, the searches it ran, the model and the time go into a local SQLite file. Nothing is scored yet.
4. **Count by fixed rules.** Is the brand named in the answer (whole word, any alias)? Is one of its domains among the sources? Is it the first tracked brand named? A brand's rates only use questions that don't already name it, so "Is Ledgerline any good?" can't pad Ledgerline's score.
5. **Separate signal from noise.** Each rate gets a 95% range: the wider of a Wilson interval and a bootstrap over whole questions, because the three tries of one question tend to agree. The latest run is compared with the run before and with the run closest to four weeks earlier (it must be 21 to 35 days back, or that comparison is skipped). Each comparison only uses the tries both runs made: the same questions, engines and try numbers, so an engine that stopped part-way can't move the pooled rate. A change is called real only when its 95% range leaves out zero **and** it passes a Benjamini-Hochberg check. One report makes dozens of comparisons (every brand, measure and engine, against two earlier runs), and at 95% a few of them leave out zero by luck. Your brand's headline comparisons, all engines together, are checked as one small group; the breakdowns by engine and the rivals as another.
6. **Check against your own data.** Bing, Search Console and GA4 exports are read (never written), and their four-week change is compared with the probes' four-week change: they agree, your data moved first, or they differ. There is no verdict when no run sits 21 to 35 days before the latest one, or when the export ends more than two weeks away from it.
7. **Read the results.** `answershare site` builds the dashboard and `answershare memo` writes the memo.

The full reasoning, including what each choice gives up, is in [DECISIONS.md](DECISIONS.md).

## See it in motion

<p align="center">
  <img src="docs/dashboard-tour.gif" width="100%" alt="Animated tour of the demo dashboard: switching between All engines, Gemini and Claude changes the headline rate; hovering the 'Over time' chart shows each run's rates with Ledgerline's 95% range; clicking a question opens its answers, and stepping through tries 1 to 3 shows Claude naming different brands each time; the page ends with the Monday memo.">
</p>

## Run the demo

The demo needs no keys and makes no calls. It simulates eight weekly runs for **Ledgerline**, a fictional payroll app, against four fictional rivals, with a change on 23 November that raises both how often Ledgerline is named and how often its site is cited. With ten questions, only the jump in citations is big enough to be called real; the naming rate rises too, but not beyond the noise. That is the ranges doing their job. Every brand and site in it is invented, and every domain ends in `.example`.

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/MrSinux/AnswerShare.git
cd AnswerShare
uv sync
uv run answershare demo --site site-build
```

Then open `site-build/index.html` in a browser. It works straight from disk; there is no server. The [live demo](https://mrsinux.github.io/AnswerShare/) is the same build, made from the code by a GitHub Actions workflow at each release. The demo's memo is written to [`examples/demo/memo.md`](examples/demo/memo.md).

To run the tests, which include a check that every number in this README still comes out of the demo:

```bash
uv run pytest
```

## Track your own brand

```bash
uv sync --extra gemini               # adds Google's SDK for the Gemini engine
uv run answershare init              # writes answershare.toml to fill in
uv run answershare check             # are the engines ready? asks nothing
uv run answershare run               # shows the plan and the cost, then asks y/N
uv run answershare report            # the latest numbers in the terminal
uv run answershare memo -o memo.md   # the Monday memo
uv run answershare site              # the dashboard, in site-build/
```

`run` also takes `--engines claude`, `--samples 5`, `--questions id1,id2`, `--label "after the pricing page"` and `--resume RUN_ID`, which fills in whatever a stopped run missed. Answers are stored next to the project file in `answershare-data/`, which is git-ignored.

### The engines

| Engine | What AnswerShare calls | What you set up | Cost |
| --- | --- | --- | --- |
| **Gemini** | Google's `google-genai` SDK, model `gemini-3.5-flash-lite`, with the Google Search tool turned on | An API key from [Google AI Studio](https://aistudio.google.com/apikey) on a project with **billing turned on** | Billed by Google: per Google's pricing page in December 2026, the first 5,000 searches a month are free, then $14 per 1,000, plus the model's tokens. A run of ten questions with three tries is 30 searches |
| **Claude** | [Claude Code](https://code.claude.com/docs) in headless mode (`claude -p`), model `sonnet`, with only its web search tool | Claude Code signed in to your Claude plan | $0 extra; it counts against your plan's usage |

**Gemini key.** Set `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in your shell, or keep it in a `.env` file that you never commit and run with `uv run --env-file .env answershare ...`. On Windows you can store it in Credential Manager instead, so it is never in a file: copy the key, then in PowerShell run `cmdkey /generic:AnswerShare/gemini /user:gemini "/pass:$(Get-Clipboard)"`. The key goes from the clipboard to the store without showing on screen or landing in your shell history.
**Gemini needs billing.** Google Search on Gemini isn't free on a new key any more. On 19 December 2026 a new key's calls were refused three ways: `gemini-2.5-flash-lite` (the last model whose free tier included search) with "no longer available to new users", `gemini-3.5-flash-lite` on the free tier with "You exceeded your current quota", and the same project on prepaid billing with no credits with "Your prepayment credits are depleted". None of them was charged. AnswerShare stops the Gemini engine on each with a plain message (at once for a quota of 0 or a daily quota, otherwise after three waits), so the rest of the run carries on with Claude. If you turn billing on, set a budget alert in Google Cloud. To stay at $0, run `--engines claude`.

**Models.** Both can be changed in the project file, under `[engines.gemini]` and `[engines.claude]`, for example when Google retires a model. Google shut down `gemini-2.5-flash` on 1 December 2026 and has closed `gemini-2.5-flash-lite` to new keys, pointing them to `gemini-3.5-flash-lite`, so that is the default.

**Claude Code.** AnswerShare uses `ANSWERSHARE_CLAUDE_BIN` if you set it, otherwise `claude` on your `PATH`, otherwise the newest copy inside the VS Code, VS Code Insiders or Cursor extension folders. Each question runs in a new empty folder with `--safe-mode`, no MCP servers, slash commands off and only the WebSearch tool, so your CLAUDE.md, skills, plugins, hooks and MCP servers can't shape the answer (settings an organization's admin manages still apply). Three guards keep it on your plan:

- before the first question, API-key variables are removed from the child process and `claude auth status` (which makes no model call) is read: an API-key, Bedrock, Vertex or Foundry sign-in stops the run before anything is asked. If your version of Claude Code can't report its sign-in, the run starts and every answer's sign-in is checked instead, so at most one call could be billed before it stops;
- the run stops if an answer reports paid extra usage on your plan;
- the run stops once an answer reports plan usage at or above 80% (`max_plan_utilization` in the project file).

The last two are read from the answers themselves, so the call that reports them has already been made; the run stops right after it.

When an engine hits a limit, the run keeps what it has, stops that engine and tells you the `--resume` command to finish later.

### The project file

```toml
[project]
name = "Ledgerline"

[brand]
name = "Ledgerline"
aliases = ["Ledger Line"]       # other spellings that count as naming you
domains = ["ledgerline.example"] # subdomains count too

[[rivals]]
name = "PayNest"
domains = ["paynest.example"]

[run]
engines = ["gemini", "claude"]
samples = 3

[[questions]]
id = "best-payroll-sme"
intent = "category"              # category | problem | comparison | brand
text = "What is the best payroll software for a small business in Malaysia?"

[[firstparty]]                   # optional: numbers your site already records
name = "Bing Copilot citations"
file = "exports/Bing AI Daily*.csv"  # a glob; if several match, the last by name is used
date_column = "Date"
value_column = "Citations"
kind = "daily"                   # or "snapshot" for exports of 28-day totals
```

`answershare init` writes a commented starter file, and [`examples/demo/project.toml`](examples/demo/project.toml) is a full one with twelve questions and three first-party series.

## What you get

| | |
| --- | --- |
| ![Over time: two small charts, named in answers and site cited as a source, with Ledgerline's line and its shaded 95% range rising after 23 November while four rivals are drawn in gray](docs/screenshots/trend.png) | ![You and your rivals: bars with whiskers for the share of answers naming each brand; next to it, sources to win, the sites cited in answers that named a rival but not Ledgerline](docs/screenshots/brands-sources.png) |
| **Over time**: each run with your 95% range, rivals in gray | **Rivals and sources to win**: where to get listed next |
| ![Question grid: one row per question with three dots per engine for the three tries, filled when the answer named Ledgerline, and which rivals were named instead](docs/screenshots/questions.png) | ![Answer reader: Gemini's and Claude's answers to one question side by side, with Ledgerline highlighted in blue, rivals in gray, buttons for tries 1 to 3 and the sources each engine listed](docs/screenshots/answers.png) |
| **Every question, every try**: one dot per answer | **Read the answers**: highlights, sources, all three tries |
| ![Does your own data agree: three cards for Bing Copilot citations, Google AI impressions and GA4 visits from AI assistants, each with its four-week change and a verdict](docs/screenshots/firstparty.png) | ![The Monday memo rendered in the dashboard: bottom line, where you stand by engine, what changed beyond the noise, and a numbered to-do list](docs/screenshots/memo.png) |
| **Your own data**: does it agree with the probes? | **The Monday memo**: what changed and what to do |

### A memo, from the demo

> **Bottom line:** AI answers name Ledgerline in 48% (±15) of answers, against 83% (±10) for PayNest, with no change beyond the noise. But they cite its site more often: 2% of answers on 2026-11-16, 25% now, which is bigger than the noise.
>
> **Do this Monday**
> 1. **Get onto smeplaybook.example.** AI cited it in 27 answers that named a rival but not Ledgerline (for example "We run payroll in spreadsheets. What should we move to?"). Most-cited page: https://smeplaybook.example/guides/running-payroll
> 2. **Get onto hrtechreview.example.** AI cited it in 26 answers that named a rival but not Ledgerline (for example "What is the cheapest payroll software that handles EPF, SOCSO and EIS automatically?"). Most-cited page: https://hrtechreview.example/best-payroll-software-malaysia
> 3. **Make "Which payroll and HR app should a 20-person startup in Kuala Lumpur use?" a sure thing.** Gemini names Ledgerline in 2 of 3 tries. You're close; strengthen the page it should cite.
> 4. **Claude read https://ledgerline.example/compare/paynest but didn't cite it** for "What is the best payroll software for a small business in Malaysia?" in 2 of 3 tries. Put the direct answer near the top of that page.

Shortened; the full memo is in [`examples/demo/memo.md`](examples/demo/memo.md). The to-do list has up to six items, each drawn from one rule: sources cited in answers that named a rival but not you, questions where rivals are named and you never are, questions about you where your own site is never cited, questions you win only sometimes, and pages an engine read but didn't cite. If no tracked rival is named at all, the first two rules fall back to every answer that leaves you out.

## The numbers, defined

| Number | Meaning |
| --- | --- |
| **Named** | Share of answers whose text names the brand or an alias, as a whole word, ignoring case. Link addresses don't count; link text does. |
| **Site cited** | Share of answers whose sources include one of the brand's domains or a subdomain. For Gemini, the sources are the pages in its search grounding; for Claude, the links in its final answer. |
| **Named first** | Share of answers where the brand is the first tracked brand named. |
| **Share of voice** | The brand's share of all tracked-brand mentions, on questions that name no tracked brand. |
| **95% range** | The wider of a Wilson interval and a bootstrap that resamples whole questions (used once there are five or more questions). The bootstrap has a fixed seed, so the same answers always give the same range. Written "48% (±15)" when it sits evenly around the rate, and as the range itself, "13% (0% to 30%)", when a ± would run below 0% or above 100%. |
| **Real change** | The 95% range of the difference leaves out zero (the wider of Newcombe's interval and a paired bootstrap over the questions both runs asked, using only the tries both runs made), and the change passes a Benjamini-Hochberg check at 5% within its group: your brand's headline comparisons, or all the breakdowns. |
| **Near miss** | Claude read one of your pages while searching but didn't cite it. A hint about which page to fix. |

Ten questions, three tries and two engines give ranges of roughly ±15 points. To narrow them, add questions; more tries of the same question help less, because they tend to agree.

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.11+ (standard library only for the core: `sqlite3`, `tomllib`, `csv`, `argparse`) |
| Gemini engine | [`google-genai`](https://github.com/googleapis/python-genai), an optional extra |
| Claude engine | [Claude Code](https://code.claude.com/docs) CLI in headless mode, streamed JSON output |
| Storage | SQLite, one file per project |
| Dashboard | One HTML page, one stylesheet and plain JavaScript drawing SVG; data in `data.js` so it opens from disk |
| Windows key storage | Credential Manager, read with `ctypes` |
| Tooling | [uv](https://docs.astral.sh/uv/), pytest, Ruff; one test file rebuilds the demo and checks every number in this README against it |
| CI | GitHub Actions on Ubuntu (Python 3.11 and 3.14) and Windows (3.14): the README's commands as written, a check that the committed demo matches a fresh run, tests with and without the Gemini SDK, lint, a script check of the dashboard, and a gitleaks scan of every commit; at each release, a second workflow builds the demo and publishes it to GitHub Pages |

## Project structure

```text
src/answershare/
  cli.py          the answershare command: init, check, run, report, memo, site, demo
  config.py       reads and checks the project file
  engines/        gemini.py (google-genai), claude_cli.py (Claude Code headless), base.py
  runner.py       asks the questions: tries outside, questions inside, per-engine pacing, resume
  store.py        SQLite: runs and raw answers
  models.py       the shared records: questions, brands, answers, sources
  detect.py       the counting rules: names, aliases, domains, overlaps
  stats.py        Wilson, bootstraps, Newcombe, Benjamini-Hochberg, real-change test
  report.py       scores on read, builds every number the dashboard and memo use
  memo.py         the Monday memo, by rules
  firstparty.py   reads Bing, Search Console and GA4 exports: any CSV with a date and a number
                  (UTF-8 or UTF-16, comment lines skipped, ISO, day-first or month-first dates)
  credentials.py  the Gemini key from the environment or Windows Credential Manager
  site.py         writes the dashboard
  demo.py         the fictional demo: simulated engines run through the real pipeline
  web/            index.html, app.js, style.css
  templates/      the starter and demo project files
examples/demo/    the demo's project file, first-party CSVs and memo
tests/            counting rules, statistics, both engines (with fakes), first-party, the whole pipeline
```

## What has been tested

- **The Claude engine has run for real:** 84 answers on 17 December 2026 for three real projects, on Windows 11 with Claude Code 2.1 signed in to a Claude plan, with no errors and no guard stops.
- **The Gemini engine hasn't answered a live question.** Its calls reached Google on 19 December 2026 and were refused for billing (see [The engines](#the-engines)), and no credits were bought to test it. It is built on Google's SDK and tested against a stand-in that returns the SDK's response shapes, including those refusals. `run --engines claude` works on its own.
- **Everything between the engines and the outputs** (counting rules, statistics, the memo, first-party files, resume, the dashboard data) is covered by the tests, which run in CI on Ubuntu with Python 3.11 and 3.14 and on Windows with Python 3.14. macOS hasn't been tested.
- **The dashboard** has been checked in Chromium, in light and dark, by keyboard alone and with reduced motion. Other browsers haven't been tested.
- **The demo is simulated.** Its engines are stand-ins with fixed seeds, run through the real pipeline, so it shows how the numbers behave, not how real engines answer.

## Limits

- **API answers are not the consumer apps.** The Gemini API with search and Claude Code with web search are close to, but not the same as, the Gemini app or claude.ai, which add their own instructions, location and memory. AnswerShare asks the same way every run, so its trend is meaningful even where one answer differs from what one person would see.
- **ChatGPT, Perplexity and Google's AI Overviews aren't probed.** None has a free way in. They show up only indirectly, through the first-party check: GA4 counts visits from ChatGPT and other assistants, and Search Console counts Google AI impressions.
- **The questions decide the answer.** Rates describe your question set, not the whole internet. Write questions customers really ask, and keep the set stable between runs so runs compare.
- **Fixed rules miss paraphrases.** "The payroll app from Penang" won't count as naming you. Aliases cover the common cases, and every answer can be read in the dashboard.
- **Quotas and limits.** A long run can hit Gemini's rate limits or your Claude plan's guard; `--resume` finishes it later.
- **Small samples give wide ranges.** That is the point of showing them: a 5-point move on ten questions is usually noise, and the dashboard says so.

## Decisions

Why it asks three times, why rules and not AI do the counting, why only unprompted questions count, and what each choice gives up: [DECISIONS.md](DECISIONS.md). What changed in each version: [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). The demo's brands, sites, answers and numbers are fictional.
