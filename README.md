# Rattle 5

Rattle 5 reads published Rust crates, looks for signs of malware, and works out which ones could go through
[Rattle](https://github.com/anthropics/rattle), Anthropic's language for code that comes with a checked proof.

Live: [rattlefive.com](https://rattlefive.com) · X: [@rattle5ive](https://x.com/rattle5ive)

Independent project. Not affiliated with or endorsed by Anthropic.

## Where it stands

| Stage | What it does | Status |
|---|---|---|
| Scan | Reads every file of a crate for signs of malware | Live |
| Precheck | Compares the source with Rattle's documented limits and estimates whether it could pass | Live |
| Repair | Makes small edits that take out something Rattle doesn't support, then prechecks again | Live, early |
| Rattle | Builds the crate with Rattle's compiler, which generates and checks the proofs | First crates checked: 2 verified, 2 turned down |

The precheck and Repair give estimates from reading source text. Only Rattle can
verify a crate. A flag from the scan means a person should look closer; it isn't proof of malware.

## First Rattle results

Run on GitHub's machines on 22 December 2026 with the compiler from this repo's releases. Each crate's published source
went in unchanged. [The run and its logs](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51084152849) are public.

| Crate | Result |
|---|---|
| `adler2` 2.0.1 | **Verified** |
| `equivalent` 1.0.3 | **Verified** |
| `rand_core` 0.10.1 | Turned down. The compiler couldn't find an impl that `src/unwrap_err.rs` relies on. |
| `itoa` 1.0.19 | Turned down. It turns a raw pointer to one slice type into another, among other things the compiler doesn't take. |

Verified means that Rattle's compiler generated and checked proofs that the crate has no undefined behavior, whatever its
input. The code may still panic, and this doesn't show that it computes the right answer. Turned down is a limit of Rattle's
compiler at this commit, not a bug found in the crate.

## Safety

- A crate's code is never run. The scan, the precheck and Repair only read it, in memory, and never unpack it to disk.
- The Rattle check compiles and proves a crate on a separate machine. It doesn't run it.
- The precheck parses each crate in a separate process with a time limit and an empty environment.
- Flagged crates never move on to the later stages.
- Rattle is a research preview. Its README says it isn't security audited and shouldn't be used to verify untrusted
  or malicious code.

## Run it

You need Python 3.11 or newer. There is nothing to install.

```
python server.py
```

Then open http://127.0.0.1:8787. It starts scanning at once, using crates.io, the GitHub API and
[OSV](https://osv.dev). It keeps its results in `data/registry.db`.

| Option | Meaning |
|---|---|
| `--port 9000` | Use another port |
| `--pace 0.12` | Seconds between the files shown on the page |
| `--db PATH` | Keep the registry somewhere else |
| `--no-precheck` | Leave out the precheck and Repair |
| `--public` | Close the queue box, and take a GitHub token only from the environment |

GitHub allows 60 API requests an hour without a token. Set `GITHUB_TOKEN` to raise that. A read-only token with no
extra permissions is enough. Without `--public`, Rattle 5 also uses the GitHub CLI's token if you are signed in to it.

## Check our precheck run

On 22 December 2026 we prechecked 100 widely used crates twice, with fresh downloads. Every download matched the
SHA-256 that crates.io publishes, and both runs gave the same results file:

```
2146cd59df54d4d2855795d0f200bd90e0ac57d688f5753f436bd81c3aac9822
```

To repeat it, which takes about a minute:

```
python -m rattle_stage.evidence evidence/crates.jsonl 100 run.json
```

Compare the `sha256` on the two `"kind": "run"` lines with the hash above. `evidence/results.jsonl` is our results
file. The hash changes if the rules in `rattle_stage/prescan.py` change.

## What's in here

| Path | Contents |
|---|---|
| `server.py` | The scan loop, the live event stream and the small web API |
| `scanner/` | Downloads, malware rules, license checks and the registry |
| `rattle_stage/prescan.py` | The precheck's rules, each marked with the Rattle document it comes from |
| `rattle_stage/repair.py` | Repair's edits, and what each one changes |
| `rattle_stage/workspace.py`, `outcome.py` | Sets a crate up for Rattle and reads the build's outcome. Not yet used on a real Rattle build. |
| `web/` | The page |
| `compiler/` | Builds Rattle's compiler from source, and has it check a crate |
| `tests/` | `python -m unittest discover -s tests -t .` |

The rules follow Rattle at commit
[`3237c1496`](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56).

## License

[Apache 2.0](LICENSE), the same as Rattle. It covers the code and the evidence files, not the banner image
(`web/banner.webp`). The crates that Rattle 5 reads keep their own licenses.
The Rattle compiler in this repo's releases is Anthropic's work, with its own license and notices in the download.
