# Changelog

Every version of AnswerShare and what changed in it, newest first. The middle number goes up for something new, the last one for a fix. The reasoning behind the bigger choices is in [DECISIONS.md](DECISIONS.md).

## [1.0.0] - 2026-12-31

The first release: ask AI assistants the questions your customers ask, three times each, and see how often they name your brand and cite your site.

**New**

- Two engines. Claude runs through Claude Code on your own plan and adds no bill. Gemini 3.5 Flash-Lite with Google Search is built and tested against a stand-in, but it needs billing on your Google Cloud project and hasn't answered a live question yet.
- Counting by fixed rules, not by AI, with every answer, source and search kept in a local SQLite file.
- A 95% range on every rate. A change is called real only when its range leaves out zero and it also passes a check for the many comparisons in one run.
- Guards on your Claude plan: Claude stops after the first answer that reports paid overage or plan usage of 80%, and `--resume` finishes the run later.
- A check against your own Bing, Search Console and GA4 exports, which are read and never changed.
- A one-page dashboard and a "what to do Monday" memo, both built by rules.
- A demo with a made-up payroll brand, so you can see all of it without an account or a key.

**Fixed before release, after the first real run, two reviews and two tests by fresh eyes**

- Two runs are now compared on the same questions, engines and number of tries. An engine that stopped part-way used to be able to pass for a change. When one does stop, the report, memo and dashboard now say how much it answered.
- Noise is no longer called a change. The demo used to report a move by a rival as real, though the simulation never moved it.
- The memo no longer says "nothing urgent" when the answers name neither you nor any rival you track.
- Claude Code's sign-in is checked before the first question. If it can't be read, the first answer has to show a plan sign-in, or Claude stops there.
- A misspelt section or setting in the project file is now named. Most used to be ignored, which could change the numbers or bring back an engine you had left out.
- A new project starts with Claude alone, so nothing is billed unless you add Gemini yourself.
- `run` won't ask the starter file's example questions, and `check` also reads your own exports.
- Every hint in the terminal is now a command you can paste, with the right project file and run number in it.
- Each run remembers the questions it asked. Adding a question used to make every earlier run look incomplete, and the "counted over" line counted the project file instead of the run.
- A run of only some questions says so in the report, memo and dashboard.
- A run whose questions all name your brand has nothing to count, so its rate shows as "n/a". It used to show as 0%.
- Two runs with no question in common are no longer reported as "nothing moved".
- Numbers meant for Gemini alone get no verdict when Gemini wasn't asked. They used to be set against Claude without a word.
- A run you resume counts only the calls that are left, and `--label` shows next to the run.
- Your own exports are only compared with the answers when both cover about the same four weeks.
- The memo no longer says Claude "read" a page that only came up in its search results.
- Broken project files, unreadable exports, damaged databases and wrong paths now give a clear message instead of a crash, and more date layouts are read.
- The dashboard works by keyboard and respects reduced motion.
