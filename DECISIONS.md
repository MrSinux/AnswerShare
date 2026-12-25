# Decisions

Why AnswerShare works the way it does. Each entry says what was chosen, what was
given up, and why.

## 1. Measure the answer, not a ranking

Search used to return ten links, and SEO measured where you ranked among them. An AI
assistant returns one answer. Either it names you or it doesn't, and either it links to
your site or it doesn't. So the core metric is **share of answers**: of the answers to
questions your customers ask, how many name you. Citation rate (your site listed as a
source) and "named first" sit next to it.

## 2. Ask every question several times

Ask an assistant the same question twice and you can get two different lists. A tracker
that asks once and reports "you dropped from 3 mentions to 2" is mostly reporting noise.
AnswerShare asks each question 3 times per engine by default and shows every rate with a
95% range. A change between runs is only called real when its range doesn't include zero
and it also passes the multiple-comparisons check in decision 3.

Given up: three times the calls. On a Claude plan that costs time and plan usage, not money; on Gemini it also means about three times the billed searches.

## 3. Error bars that allow for clustered answers

The three answers to one question tend to agree with each other, so they are not three
independent coin flips. Treating 10 questions × 3 tries as 30 independent answers would
make the ranges too narrow. Each range takes the **outer edges** of two intervals:

- a Wilson interval, which treats every answer as independent, and
- a bootstrap that resamples whole questions, which allows for answers to one question
  agreeing.

Changes between runs use the same idea: the outer edges of Newcombe's interval for a
difference and a paired bootstrap over the questions both runs asked. Each run's bootstrap
has a fixed seed, so the same stored run always gives the same numbers.

One report can make many comparisons: in the demo, five brands, two measures and three engine
views against two earlier runs make 60. A few of 60 ranges can leave out zero by luck, and an
early version of the demo duly called a rival's change "real" although the simulation never
moved it. So a change is called real only if its range leaves out zero **and** it passes a
Benjamini-Hochberg check (5% false discoveries). The comparisons are split into two groups,
fixed in the code and the same for every project: the brand's headline (all engines together, named and
cited, against each earlier run: four comparisons), and everything else. A single group of
60 would make the headline almost impossible to move with ten questions; keeping the
headline small spends the evidence on the question the memo's bottom line answers. The demo shows the
difference: its one real change, in citations, passes in the group of four and would not in a
single group of 60.
The cost: with ten questions, only large changes are called real. In the demo, citations
rising from 2% to 25% pass; the naming rate rising from 30% to 48% does not.

## 4. Only count questions that don't already name the brand

"Is Ledgerline any good?" will always mention Ledgerline. Counting it would inflate the
rate and say nothing about whether AI recommends the brand unprompted. A brand's rates
only use questions whose text doesn't name that brand, using the same matching rules as
the answers. Questions that do name it still run, and their answers can be read in the
dashboard.

## 5. Count with fixed rules, not with AI

Mentions and citations are counted by deterministic rules: whole-word, case-insensitive
matching of the brand's name and aliases in the answer's visible text, and matching the
brand's domains (including subdomains) against the engine's source list. Where one
brand's name sits inside another's ("Nest" inside "Nest Payroll"), the longer match wins.

Given up: a model could catch paraphrases such as "the payroll app from Penang". Gained:
every number can be checked by hand, rerunning gives identical results, and scoring costs
nothing. Aliases cover the common misses.

## 6. Store raw answers, score when reading

The database keeps what each engine said and which sources it listed. Scores are
recomputed every time a report is built. Fixing an alias or adding a rival re-scores the
whole history consistently, with no rescoring step. (The one schema change so far, a record
of which questions each run asked, is added by itself when an older database is opened.)

## 7. $0 with Claude; Gemini needs billing

| Engine | How it is reached | Cost |
|---|---|---|
| Gemini | Official `google-genai` SDK with Google Search grounding, on a Google AI Studio key with billing on, model `gemini-3.5-flash-lite` | Billed by Google for each search the model runs, often more than one a question: the first 5,000 a month free, then $14 per 1,000, plus tokens (Google's pricing page, December 2026) |
| Claude | Claude Code in headless mode with only its web search tool, on the user's Claude plan | $0 extra; counts against plan usage |

I haven't found a way to probe ChatGPT, Perplexity or Google's AI Overviews live that adds
no cost, so they are not called. They are covered indirectly by the first-party check (8): GA4 shows
visits from ChatGPT and other assistants, and Search Console shows Google AI impressions.

The Claude adapter has three guards to keep it on the plan. Before the first question it
removes API-key variables from the child process and asks `claude auth status` (no model
call) whether Claude Code is signed in to a Claude plan; with any sign-in that bills per call,
Claude isn't asked anything. If the sign-in can't be read, the first answer has to show a plan
sign-in or Claude stops there. During the run Claude stops as soon as an answer
reports paid extra usage, or plan usage at or above a set share (80% by default). Those
two are read from the answers, so the answer that reports them has already been made. The
guards stop Claude, not the run: Gemini carries on if it is in the project file. A new project
starts with Claude alone, so an engine that bills is only ever used when its name is there.

Gemini was meant to be free too, and wasn't by the time it was tested. Google lists free
Google Search on `gemini-2.5-flash-lite`, and older keys may still have it; on 19 December 2026
a new key was refused on it ("no longer available to new users"), refused search on the free
tier of `gemini-3.5-flash-lite` (quota exceeded), and refused again once its project was on
prepaid billing with no credits. So Gemini stays as an engine, documented as needing
billing, and the $0 setup is Claude plus first-party data. Dropping Gemini would have lost
the comparison between engines. Each kind of
refusal stops the Gemini engine with a plain message, so a run carries on with Claude.
The default model is `gemini-3.5-flash-lite`, the one Google points new keys to. Given up:
Flash-Lite is a small model, so its answers may name fewer brands than the Gemini app does.
The model is one line in the project file.

## 8. Check the probes against first-party data

Probes are a sample of questions. First-party numbers are what actually happened: Bing
Webmaster Tools reports Copilot citations, Search Console reports AI impressions, GA4
reports sessions from AI assistants. AnswerShare reads any CSV with a date and a number.
For daily data it compares the last 28 days with the 28 before; for an export that already
holds 28-day totals, such as a weekly history file, it compares the latest export with the
one about four weeks earlier. Either way it then compares that direction with the probes
over about the same four weeks: the latest run against the run 21 to 35 days before it. When
they disagree, the memo says so instead of picking one. When no run sits that far back, when
the two exports aren't 21 to 35 days apart, or when the data ends more than 14 days away from
the latest run, there is no verdict: the two would be measuring different periods.

## 9. API answers are not the consumer apps

The Gemini API with grounding and Claude Code with web search are not identical to the
Gemini app or claude.ai: the consumer apps add their own instructions, location,
personalisation and memory. AnswerShare is a **consistent probe**, asked the same way
every run, so the trend is meaningful even where a single answer differs from what one
user would see. Claude runs with a short neutral instruction ("a member of the public is
asking") instead of Claude Code's coding prompt.

## 10. Keep your own setup out of the Claude probe

Claude Code normally loads the user's notes, settings, plugins and connected services.
Each question runs in a new empty folder with `--safe-mode`, no MCP servers, slash
commands off and only the WebSearch tool, so the user's own notes, skills, plugins, hooks
and connected services can't shape the answer. Settings an organization's admin manages
for Claude Code still apply, and the probe can't switch those off.

## 11. What counts as cited differs by engine, and is recorded as such

- Gemini: the pages in its grounding metadata. Gemini hides each one behind a short-lived
  Google redirect; AnswerShare reads the real address from the redirect header without
  fetching the page.
- Claude: the links in its final answer. Claude Code also exposes every search result it
  was shown, so AnswerShare records a **near miss** when your page came up in the search and
  wasn't cited. Claude sees a result's title and address there, not the page itself, so it is a
  hint about which page to look at, not a verdict on what the page says.

## 12. A memo written by rules

The "what to do Monday" memo is assembled from the report by fixed rules: the sources
cited in answers that named a rival but not you, the questions where rivals are named
and you never are, questions about you where your own site is never cited, the questions
you win only sometimes, and near misses. When no tracked rival is named at all, which
happens in real markets full of brands you didn't list, the first two rules fall back to
every answer that leaves you out, so the memo never says "nothing urgent" to a brand at
zero. Every number traces back
to a count. An AI-written summary would read more smoothly, but it could
also state things the data doesn't support.

## 13. A public demo with fictional data only

The live demo uses invented brands on `.example` domains (reserved for documentation),
simulated answers and made-up first-party numbers. The simulation runs through the same
runner, store, scoring and dashboard as a real run, so the demo exercises the real
pipeline. Real runs, keys and first-party exports stay on the owner's machine and out of
git. The live copy is built from the code by a GitHub Actions workflow at each release and
served on GitHub Pages, so it matches the latest release and nothing is uploaded by hand.

## 14. Small, boring stack

Python standard library for the core (SQLite, `tomllib`, `csv`, `argparse`); the Gemini
SDK is an optional extra. The dashboard is one HTML page, one stylesheet and plain
JavaScript drawing SVG, with the data in a `data.js` file so it also opens straight from
disk. No server, no keys in the browser, nothing to keep running.

## 15. On demand, not scheduled

Runs happen when asked. The question is how answers move over weeks, not hours, so a weekly or
monthly run is enough to see a trend, and an unattended schedule would spend plan usage, or
money on Gemini, with nobody watching.
