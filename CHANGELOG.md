# Changelog

Every version of AnswerShare and what changed in it, newest first. The middle number goes up for something new, the last one for a fix. The reasoning behind the bigger choices is in [DECISIONS.md](DECISIONS.md).

## [1.0.0] - 2026-12-31

The first release: ask AI assistants the questions your customers ask, three times each, and see how often they name your brand and cite your site.

**New**

- Two engines. Claude runs through Claude Code on your own plan and adds no bill. Gemini 3.5 Flash-Lite with Google Search is built and tested against a stand-in, but it needs billing on your Google Cloud project and hasn't answered a live question yet.
- Counting by fixed rules, not by AI, with every answer, source and search kept in a local SQLite file.
- A 95% range on every rate. A change is called real only when its range leaves out zero and it also passes a check for the many comparisons in one run.
- Guards on your Claude plan: a run stops if it sees paid overage or your plan's usage reaches 80%, and `--resume` finishes it later.
- A check against your own Bing, Search Console and GA4 exports, which are read and never changed.
- A one-page dashboard and a "what to do Monday" memo, both built by rules.
- A demo with a made-up payroll brand, so you can see all of it without an account or a key.

**Fixed before release, after the first real run and two reviews**

- Two runs are now compared on the same questions, engines and number of tries. An engine that stopped part-way used to be able to move the result.
- Noise is no longer called a change. The demo used to report a rise in brand mentions as real, and it wasn't.
- The memo no longer says "nothing urgent" when the answers name neither you nor any rival you track.
- Claude Code's sign-in is checked before the first question, so an API key that bills per call can't be used by accident.
- Broken project files, misspelt settings and unreadable exports now give a clear message instead of a crash.
- The dashboard works by keyboard and respects reduced motion.
