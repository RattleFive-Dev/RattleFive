# Why our numbers differ

Three figures have been published for the same work. They count different things, and each one adds up from the files here.

| Figure | Where it was | What it counts |
|---|---|---|
| 6,750 | The commit message of 22 December 2026, 22:16 Pacific | Crates verified after the first three batches |
| 8,652 | The README, from 23 December 2026 | Versions verified, so a crate can count more than once |
| 8,370 | The site, from 23 December 2026 until the first nightly run | Crates whose version in the site's table was verified |

**6,750** is 247 of the first 400 crates, 685 of the next 1,000 and 5,816 of the other 8,209, which is 6,748, and the two that passed in
the first run, of four crates (`rattle-2026-12-22-first.jsonl`).

**8,652** is those 6,750, then 320 versions that well-known projects use, then 1,582 crates that were still waiting.

**8,370** is the 6,750 and the 1,582, and only 38 of the 320. The other 282 are older versions of their crates, and the site's table lists one version of each.

After the first nightly run the site showed 9,556. That is the 8,370 and 1,186 of the 1,187 crates that passed that night. The other one is `eikopixel` 0.1.0, and the table lists its 0.1.1.

Since then [`counts.json`](counts.json) is written every night by [`history/counts.py`](../history/counts.py), which also says what each word means.
Numbers from before are left as they were published.

## What we don't know

- Results went into files from the second run on. We added the file for the first four crates on 29 December 2026, from the records we had and
  [that run's log](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51084152849), which agree.
- Nobody outside this project has repeated these checks yet.
