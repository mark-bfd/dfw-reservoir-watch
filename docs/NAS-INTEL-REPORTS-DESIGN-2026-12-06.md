# DFW Lake Watch intelligence reports on the NAS: design

December 6, 2026 · Draft for Mark's review

## What this adds

Every day, week and month, the NAS writes a short report that ties the water data together. It covers which lakes moved and why, how the rivers compare with normal, where the water balance does not add up, and what changed since the last report. The reports appear on the site. Every number in them comes from computed data, never from the language model.

## The rule that governs the design

**Python owns the facts; the model owns the wording.** The model never sees raw data and never does arithmetic. It receives a short list of computed facts and turns them into readable paragraphs. A checker then compares every number in its text against that list. Anything it cannot match holds the report back. Mark's December 5 rule, "don't forecast something with no data," becomes a hard check, not a request to the model.

## How it works

```
GitHub (unchanged)          NAS: new container "lakewatch-intel"                   GitHub
hourly page refresh  ──►  1 Archive ── 2 Facts ── 3 Writer ── 4 Checker ──► 5 Publish ──► Reports tab
 data/snapshot.json         every hour    Python     deepseek     Python         push the
                                          stats      v4.1 flash   number check   report files
```

| Step | What it does | Runs |
|---|---|---|
| 1 Archive | Saves the live `data/snapshot.json` from dfwlakewatch.com into a SQLite file on the NAS: every lake level, storage, gauge reading and balance term, stamped with the hour | Hourly, at :35 (after the :17 page build) |
| 2 Facts | Computes the period's statistics in plain Python: changes in level and storage, rank changes, gauges crossing in or out of normal, largest unexplained balances, new highs and lows for the period, notable rises (rain pulses). Writes `facts.json` | Daily 6:00 AM; weekly Monday 6:15 AM; monthly on the 1st, 6:30 AM (Central time) |
| 3 Writer | Sends `facts.json` and a fixed style guide to `deepseek-v4.1-flash:cloud` through Ollama. Gets back a headline and 3 to 6 short paragraphs | After step 2 |
| 4 Checker | Rejects the text if any number is not in `facts.json` (allowing for rounding), if a lake or gauge is named that is not in the facts, or if it uses forecast language ("will," "expect," "likely to," "by next week"). One retry with the reasons; if that also fails, it publishes a plain facts-only version and flags it | After step 3 |
| 5 Publish | Commits the report files to the repository under `reports/`, which adds them to the site's new **Reports** tab on the next hourly build | After step 4 |

### Report contents

| Report | Covers | Main questions it answers |
|---|---|---|
| Daily | Last 24 hours | Which lakes rose or fell most? Which rivers are above or below normal now? Any sudden rises in the latest readings? Any gauge or lake that stopped reporting? |
| Weekly | Last 7 days against the week before | Is each supplier's storage trending up or down? Which lakes' balances are not explained by the gauges, and is that persistent? |
| Monthly | Last calendar month against the month before, and the same month last year once there is a year of archive | Seasonal position: how storage compares with this time last year; which suppliers are nearest their drought-plan trigger levels (once those are added) |

**History.** Weekly and monthly reports need history the page does not keep; it holds 30 days. Step 1 starts building it the day it is installed. A one-time backfill of the last 12 months of daily lake levels (Texas Water Development Board) and daily river flows (USGS) gives the monthly report a year of context from the start.

## What runs where

| Part | Where | Why |
|---|---|---|
| Hourly page refresh | **Stays on GitHub** | Free, and keeps running through power or internet outages at home |
| Archive, facts, writer, checker | NAS, one small new container `lakewatch-intel` (Python 3.12), scheduled by its own timer | Always on; nothing runs on the Dell or the Tower |
| Language model | `deepseek-v4.1-flash:cloud`, through the `jobsearch-ollama` container already on the NAS, which is signed in to that model | Matches the rule that deployed work uses cloud flash models. One daily call is small next to the Job Board's load |
| Storage | `/volume1/docker/lakewatch-intel/` (SQLite archive, facts, report drafts, logs) | About 50 MB per year |
| Publishing | A GitHub deploy key that can write to `mark-bfd/dfw-reservoir-watch` and nothing else; commits as mark-bfd with no co-author line | Narrowest access that works; the NAS never holds Mark's main GitHub token |

## When something goes wrong

- A failed run, or a report held back by the checker, is posted to the Daily Briefing with the reason. The site keeps showing the last good report.
- If the model is unavailable, the facts-only version publishes on time. Readers still get the numbers, without the prose.
- Nothing the model writes reaches the site without passing the checker.

## Decisions for Mark

| # | Decision | Recommendation |
|---|---|---|
| 1 | Who sees the reports at first | **Private for two weeks** (written to the NAS and emailed to Mark only), then public in the Reports tab once Mark is satisfied with their quality |
| 2 | Model | **`deepseek-v4.1-flash:cloud`**, already in place on the NAS |
| 3 | Shared or separate Ollama | **Share `jobsearch-ollama`** (one small call per day); separate it later if the Job Board needs the capacity |
| 4 | One-time backfill of 12 months | **Yes**, so the monthly report has context from its first issue |

## Build order

1. Container and hourly archive (Claude). History starts accumulating right away.
2. 12-month backfill (Claude).
3. Facts and checker, tested on the archive without a model (Claude).
4. Writer, daily report only, private (Claude); Mark reads them for two weeks.
5. Weekly and monthly reports, Reports tab, then public on Mark's word.

---

## Key summary points

- Daily, weekly and monthly reports, written on the NAS; the hourly page refresh stays on GitHub.
- Python computes every number; the model only writes sentences; a checker blocks any number or forecast that is not in the computed facts.
- Uses the cloud model already on the NAS; the new access is one repository-only deploy key.

## Actions taken

| Action | Owner |
|---|---|
| Checked the NAS: `jobsearch-ollama` has `deepseek-v4.1-flash:cloud`; /volume1 has 19 TB free | CLAUDE |
| Wrote this design note | CLAUDE |

## Next steps

| # | Step | Owner |
|---|---|---|
| 1 | Review this note; answer the four decisions | MARK |
| 2 | Build steps 1 to 3 of the build order once approved | CLAUDE |

## Future actions

- Add drought-plan trigger levels and rainfall to the facts once those sources are in.
- Consider an emailed daily digest for subscribers after the reports go public.
