# Rattle 5

Rattle 5 reads published Rust crates, looks for signs of malware, and works out which ones could go through
[Rattle](https://github.com/anthropics/rattle), Anthropic's language for code that comes with a checked proof. It also reads Python and
JavaScript packages and shows what they can reach, and AI agents can ask it about a package before they install one.
[Quixote](quixote) and [Hail](hail) go a step further and try to prove that a Python or JavaScript package can't reach outside itself.

Live: [rattlefive.com](https://rattlefive.com) · X: [@rattle5ive](https://x.com/rattle5ive)

Independent project. Not affiliated with or endorsed by Anthropic.

## Where it stands

| Stage | What it does | Status |
|---|---|---|
| Scan | Reads every file of a crate for signs of malware | Live |
| Precheck | Compares the source with Rattle's documented limits and estimates whether it could pass | Live |
| Repair | Makes small edits that take out something Rattle doesn't support, then prechecks again | Live, early |
| Rattle | Builds the crate with Rattle's compiler, which generates and checks the proofs | 12,763 crate versions run so far: 8,652 verified |
| Python and JavaScript | Reads a package's code and lists what it can reach, and what's new since the release before | Live. A reading, not a proof |
| Quixote and Hail | Try to prove that a Python or JavaScript package can't reach outside itself | Early. 77 of 984 Python packages and 163 of 995 JavaScript packages proved |
| Map | Draws every package we've read as a building in a city, with lines between the ones that use each other | Live |
| Chains | Draws one day on five blockchains as places, with a building for each contract and roads between the ones used together | Live. A snapshot, not a check |
| AI agents | An MCP server that answers questions about packages in all three languages | Live |

The precheck and Repair give estimates from reading source text. Only Rattle can
verify a crate. A flag from the scan means a person should look closer; it isn't proof of malware.

## Look up a crate

[rattlefive.com/#/all](https://rattlefive.com/#/all) lists every crate and repository we've scanned. You can search it, filter it by
result or size, and sort it. Each one has its own page with a link you can share, such as
[rattlefive.com/#/crate/adler2](https://rattlefive.com/#/crate/adler2).

Paste a GitHub link or a crate's name into the search box and you get the result if we already have it. If we don't, "Check it"
scans it and prechecks it, usually within a minute or two. The Rattle check isn't part of that: those run in batches on GitHub's
machines. One visitor can ask for 6 new checks an hour. The program counts them by address, in memory only.

## Python and JavaScript

[rattlefive.com/#/python](https://rattlefive.com/#/python) and [rattlefive.com/#/javascript](https://rattlefive.com/#/javascript) list
the packages from PyPI and npm that we've read. For each one you see whether its code can use the network, read or write files, start other
programs, read environment variables, look up details of the computer, build code as it runs, or run something when it's installed,
with the file and line. We also read the release before it and mark what's new, because a new release that suddenly
reaches further is worth a look. Known security reports come from [OSV](https://osv.dev).

| Result | What it means |
|---|---|
| Keeps to itself | We found nothing that reaches outside the package, and it uses no other packages |
| Relies on others | The same, but it uses other packages, which may reach further |
| Reaches out | It reaches outside itself. That's normal for many packages. Check that the list fits what the package is for |
| Can't tell | It has compiled code or does something that this check can't follow |
| Flagged | A person should look closer |

This is our own reading of the source. It isn't Rattle and it isn't a proof, so none of these packages is called verified. Code can be
written to hide what it does, and some of that will get past it. The check never runs a package.

It works through the 10,000 most used packages of each language and then watches for new releases. The lists come from
[top-pypi-packages](https://github.com/hugovk/top-pypi-packages) and [npm-high-impact](https://github.com/wooorm/npm-high-impact). You can
ask for any other package in the search box.

## Quixote and Hail

Two command-line tools that ask a stricter question than the site's reading does: can this package use the network, files, other
programs or environment variables without being handed something that can?

| | For | Tried | Proved | Attacks refused |
|---|---|---|---|---|
| [Quixote](quixote) | Python | 984 | 77 | 181 of 181 |
| [Hail](hail) | JavaScript in Node | 995 | 163 | 248 of 248 |

Each one is two separately written programs, and a package counts as proved only when both agree. If one of them can't tell, the
answer is no, so "not proved" doesn't mean that something is wrong. They never run a package.

This is our own method, not Rattle, and nobody outside the project has reviewed it. Each folder's README has the exact claim, what it
doesn't cover, and every result.

The site marks a package only when the release it shows is the very one that was proved: with "+ proof" in the tables, a note on
the package's page and a white square on its roof on the map. When a new release comes out, the mark goes until that one is proved too.

## The map

[rattlefive.com/#/map](https://rattlefive.com/#/map) puts every package we've read in one place. There's a city each for Rust, Python and
JavaScript. Each building is one package, colored by its result, and the most downloaded ones stand nearest the middle.

- See it flat, turn it in 3D, or walk the streets.
- A building's height shows its lines of code or how many packages use it.
- Pick a package and its links light up: white for the ones it uses, orange for the ones that use it.
- Each package has its own link, such as [rattlefive.com/#/map/python/requests](https://rattlefive.com/#/map/python/requests).

The links are the ones that packages list themselves, and a link shows only when we've read both ends. Links between Rust crates aren't
collected yet. The map grows as we read more packages, and it's redrawn every 10 minutes at most.

## The chains

[rattlefive.com/#/chains](https://rattlefive.com/#/chains) uses the same engine to draw five blockchains as places: Ethereum, Base, Robinhood
Chain, Solana and Bitcoin. It shows a sample of one day, 24 December 2026, and doesn't update itself. Nothing on it has been checked or
proved by Rattle 5.

- Each building is a contract that was called in the sample. Its height is calls, accounts or roads, and its color is when else we saw it:
  90 or more days ago, 7 to 30 days ago, or only that day.
- A road joins two contracts that were used in the same transactions at least 3 times, and clearly more often than in 40 shuffled copies of the
  ledger. Ethereum has 203 roads, and the shuffled copies average 14.
- Bitcoin is open country. The map draws the 779 addresses that were paid more than once, and only counts the 26,350 that were paid once.
- A solid way between two chains means that one settles on the other. A broken one means an outside bridge.
- Where things stand is our choice, because a blockchain has no geography.

Wallets are left out and Bitcoin's addresses aren't in the data, because either could belong to a person. Most names come from the contract
or its published source, and anyone can pick any name, so check the address.

To make it again, run these from `chains/` in order: `sample.py`, `collect.py`, `build.py`, `names.py`, and `build.py` once more. The top of
each file says what it takes. A new run samples new blocks, so its numbers will differ. They use public servers, so go gently.

## For AI agents

Coding agents add packages on their own. This lets yours ask first, with no sign-in:

```
claude mcp add --transport http rattle5 https://rattlefive.com/mcp
```

Other apps take `https://rattlefive.com/mcp` as a remote MCP server.

| Tool | What it does |
|---|---|
| `check_package` | What we know about one Rust, Python or JavaScript package. If we haven't read it, it's read then |
| `check_project` | Looks up to 300 packages at the versions a project uses |
| `find_packages` | Searches by name and result |

Answers are in our own words and never pass on text that a package's author wrote, because an agent could take that for an instruction.
New checks count toward the same 6 an hour as on the site. Looking up what's already there doesn't.

## Check your project

[rattlefive.com/#/project](https://rattlefive.com/#/project) takes a Rust project's `Cargo.lock` and shows which of its packages are
verified, turned down or not checked yet, at the exact versions it uses. For Python it takes `poetry.lock`, `uv.lock` or
`requirements.txt`, and for JavaScript `package-lock.json`, and shows what the packages can reach. The browser reads the file and sends only the names
and versions of packages from crates.io, PyPI or npm. Packages that the file says are your own, or come from git or a private registry, are counted but not sent.
The site doesn't keep the list. Each package was checked on its own, so this doesn't prove that a whole project is safe.

## Holders choose what gets checked next

[rattlefive.com/#/holders](https://rattlefive.com/#/holders) lets a wallet that holds at least 10,000 RFIVE vote for 3 packages in each
round. We count a round when we're about to run a batch, and the top 20 go into it. Votes choose what gets checked. They have no
part in the result. You can vote for packages that the scan didn't flag and the precheck rated "likely" or "possible", and that
Rattle hasn't run yet.

Holders' scans go ahead of other visitors', with 30 new checks an hour. They can also line up the packages of a project that we haven't
read, in any of the three languages, 30 at a time. A package that holders picked says so on its page. Everything else on the site stays open to everyone.

To sign in, you sign a short text in Phantom, and the server reads the wallet's RFIVE balance from a public Solana server. Nothing in
the code makes, asks for or sends a transaction. Your address is stored with your votes until the round is counted, because
the balance is read again then. After that the votes are deleted. The code is in [`scanner/holders.py`](scanner/holders.py) and
[`web/holders.js`](web/holders.js).

## First Rattle results

Run on GitHub's machines on 22 and 23 December 2026 with the compiler from this repo's releases. Each crate's published source
went in unchanged. First came four crates by hand ([run](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51084152849)):
`adler2` 2.0.1 and `equivalent` 1.0.3 were verified, `rand_core` 0.10.1 and `itoa` 1.0.19 were turned down.

Then came every crate that the precheck had rated "likely" and that was still waiting for a check, most downloaded first: 400 on
22 December ([run](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51131908687), with 36 of them
[run again](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51212003365) after we fixed our build file) and the
next 1,000 on 23 December ([run](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51221662064)). The other 8,209 followed the
same day ([run](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51250376957)). Two of its sixteen machines were lost partway
through, so their crates were run again ([one](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51257652978),
[two](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51261084246)) with
time limits. `big-tuple` and `auto-currying` hit theirs, so they have no answer. Two more crates were left out because
crates.io's index no longer has them.

| Result | First 400 | Next 1,000 | Other 8,209 | Total | What it means |
|---|---|---|---|---|---|
| **Verified** | 247 | 685 | 5,816 | 6,748 | The compiler passed the crate with all its default features |
| Turned down | 98 | 208 | 947 | 1,253 | It uses something that Rattle's compiler doesn't take at this commit. In 206 of them, only the crate's own tests do |
| Passed, not counted | 23 | 46 | 169 | 238 | It passed, but with some default features left out, because they need another crate |
| Passed, not counted | 15 | 43 | 1,168 | 1,226 | It passed, but has no functions of its own to prove anything about |
| Passed, not counted | 8 | 2 | 26 | 36 | It passed, but it points to files that ship beside the code, which nothing here checked |
| No fair answer yet | 9 | 16 | 83 | 108 | It needs another crate, a setting or an optional feature that our build file lacks, or its published files are incomplete, or it was stopped |

So the compiler passed 8,248 of the 9,609, and we count 6,748. Every crate, with its hash and the compiler's first error, is
in [`evidence/`](evidence): `rattle-2026-12-22.jsonl`, `rattle-2026-12-23-rerun.jsonl` (which replaces it for those 36),
`rattle-2026-12-23.jsonl` and `rattle-2026-12-23-rest.jsonl`. [`compiler/sort_results.py`](compiler/sort_results.py) sorts them by
reading each crate's manifest and source, so a few crates could belong in another group. Everything was built for 64-bit Linux, so code that is only for
other systems wasn't checked.

Verified means that Rattle's compiler generated and checked proofs that the crate has no undefined behavior, whatever its
input. The code may still panic, and this doesn't show that it computes the right answer. Turned down is a limit of Rattle's
compiler at this commit, not a bug found in the crate.

## The versions that projects use

Projects often use an older version than the newest. So on 23 December we read the public `Cargo.lock` of 111 well-known Rust
projects, such as Deno, uv, bat, Agave and Zebra. They use 15,690 versions of crates.io's packages. 269 had been checked. 12,325
need other crates and 97 need others only on Windows, so Rattle 5 can't set them up yet. Of the 2,999 left, 619 were clean, in scope and
rated "likely" or "possible" by the precheck. Those ran through Rattle
([run](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51282034977)):

| Result | Versions |
|---|---|
| **Verified** | 320, of 173 crates |
| Turned down | 212, 35 of them only because of the crate's own tests |
| Passed, not counted | 54 |
| No fair answer yet | 33 |

38 of the 320 are the version that the site's table lists, and count there. The rest show on each crate's page and under "Your
project". The average share of a project's packages that are verified went from 2.1% to 4.6%. The list is in
[`compiler/batch/2026-12-23-used.jsonl`](compiler/batch/2026-12-23-used.jsonl), and the results are in
[`evidence/rattle-2026-12-23-used.jsonl`](evidence/rattle-2026-12-23-used.jsonl).

## The crates that were still waiting

Later on 23 December we ran every crate on the site that the precheck had rated "likely" or "possible" and that Rattle hadn't
checked yet: 2,531 of them, 702 likely and 1,829 possible. Two more were left out because crates.io's index gave no
checksum for them ([run](https://github.com/RattleFive-Dev/RattleFive/actions/runs/51331734607)):

| Result | Crates |
|---|---|
| **Verified** | 1,582 |
| Turned down | 751, 76 of them only because of the crate's own tests |
| Passed, not counted | 115 |
| No fair answer yet | 83 |

331 of the 1,582 are small crates from one project, [RustUse](https://github.com/rustuse), whose names start with `use-`. Each crate had 90
seconds. The list is in [`compiler/batch/2026-12-23-waiting.jsonl`](compiler/batch/2026-12-23-waiting.jsonl), and the results are in
[`evidence/rattle-2026-12-23-waiting.jsonl`](evidence/rattle-2026-12-23-waiting.jsonl).

## Safety

- A package's code is never run, in any language. The scan, the precheck, Repair and the Python and JavaScript check only read it, in memory, and never unpack it to disk.
- The Rattle check compiles and proves a crate on a separate machine. It doesn't run it.
- The precheck parses each crate in a separate process with a time limit and an empty environment. Each Python and JavaScript package is
  also read in a process of its own, with limits on time and, on Linux, memory.
- Flagged crates never move on to the later stages.
- Rattle is a research preview. Its README says it isn't security audited and shouldn't be used to verify untrusted
  or malicious code.

## Run it

You need Python 3.11 or newer and one package, which checks the signatures of holders who sign in.

```
pip install cryptography
python server.py
```

Then open http://127.0.0.1:8787. It starts scanning at once, using crates.io, PyPI, npm, the GitHub API and
[OSV](https://osv.dev). It keeps its results in `data/registry.db`.

| Option | Meaning |
|---|---|
| `--port 9000` | Use another port |
| `--pace 0.12` | Seconds between the files shown on the page |
| `--db PATH` | Keep the registry somewhere else |
| `--no-precheck` | Leave out the precheck and Repair |
| `--no-packages` | Read Python and JavaScript packages only when someone asks for one |
| `--public` | Limit how many new checks each visitor can ask for, and take a GitHub token only from the environment. The web server in front has to set `X-Real-IP` |

GitHub allows 60 API requests an hour without a token. Set `GITHUB_TOKEN` to raise that. A read-only token with no
extra permissions is enough. Without `--public`, Rattle 5 also uses the GitHub CLI's token if you are signed in to it.

Solana's public server allows about 10 balance reads in 10 seconds. Set `RATTLE5_SOLANA_RPC` to the address of another one to use that instead.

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
| `scanner/book.py`, `asked.py` | The searchable table, and the line of checks that visitors asked for |
| `scanner/atlas.py`, `web/map.js` | The map: what it draws, and the page that draws it |
| `chains/`, `data/chains.json` | Samples five blockchains and makes the data for their map |
| `scanner/chains.py`, `web/chains.js` | Serves that data, and the page that draws it |
| `scanner/holders.py`, `web/holders.js` | Holders' sign-in and votes |
| `scanner/tried.txt` | Releases that have been through Rattle without a clear answer, which nobody can vote for |
| `reach/` | The Python and JavaScript check: `python.py` and `javascript.py` read the code, `worker.py` goes through the packages |
| `reach/proved.py` | Reads what Quixote and Hail proved, for the marks on the site |
| `agents.py` | The MCP server for AI agents |
| `quixote/`, `hail/` | The provers for Python and JavaScript, each with its own README, tests and results |
| `web/lock.js`, `web/example.lock` | Reads a project's lock file in the browser, and tokio's `Cargo.lock` as an example |
| `rattle_stage/prescan.py` | The precheck's rules, each marked with the Rattle document it comes from |
| `rattle_stage/repair.py` | Repair's edits, and what each one changes |
| `rattle_stage/workspace.py`, `outcome.py` | Sets a crate up for Rattle and reads the build's outcome |
| `web/` | The page |
| `compiler/` | Builds Rattle's compiler from source, and has it check a crate |
| `tests/` | `python -m unittest discover -s tests -t .` |

The rules follow Rattle at commit
[`3237c1496`](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56).

## License

[Apache 2.0](LICENSE), the same as Rattle. It covers the code and the evidence files, not the banner image
(`web/banner.webp`). The crates that Rattle 5 reads keep their own licenses.
The Rattle compiler in this repo's releases is Anthropic's work, with its own license and notices in the download.
