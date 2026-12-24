# Hail

Hail reads an npm package and tries to prove one thing about it: that it can't reach outside itself. No network, no files, no other
programs and no environment variables.

It's part of [Rattle Five](https://rattlefive.com), which uses [Rattle](https://github.com/anthropics/rattle) to verify Rust crates. Rattle
only works on Rust, so Hail asks a question that fits JavaScript. Its sibling for Python is [Quixote](../quixote).

Independent project. Not affiliated with or endorsed by Anthropic. It has nothing to do with the packages called `hail` on PyPI and npm.

## What "proved" means

> Loading the package in Node, and calling anything in it with any arguments, can't use the network, files, other programs or environment
> variables (apart from reading `NODE_ENV`), unless the code calling it hands it something that can.

A package is proved only when two programs both say so. They were written separately and share one list, of the parts of
JavaScript that are safe to use:

1. **The prover** ([`prover.cjs`](hail/prover.cjs)) reads the source with the parser that comes inside Node. It works out what every name stands
   for and refuses anything that isn't known to be harmless.
2. **The checker** ([`checker.py`](hail/checker.py)) doesn't look at the prover's reasons. It has V8, the engine inside Node, compile each file
   without running it, and goes through the instructions that V8 would follow.

Both follow everything that the package loads, through every other package it uses. If one of them can't tell, the answer is no. A
package that runs a script when it's installed is never proved.

## Try it

You need Node 24, because the checker reads that version's instructions, and Python 3.11 or newer. There's nothing else to install.

```
git clone https://github.com/RattleFive-Dev/RattleFive
cd RattleFive/hail
python -m hail ms
```

```
ms 2.1.3: proved
Loading it in Node, and calling anything in it, can't use the network, files, other programs or environment variables
(apart from NODE_ENV), unless the code calling it hands it something that can. Two separate programs agree.
Files: 1. Read: ms 2.1.3.
```

`python -m hail ms@2.1.2` checks one release, and `python -m hail one.tgz other.tgz` checks archives that you already have. Add `--json` for an
answer that programs can read. The package's code is never run.

"Not proved" doesn't mean that something is wrong. Many packages are there to use the network or files, and others do something that Hail can't follow yet.

## Results so far

Tried on 24 December 2026 on packages from the most downloaded ones on npm:

| | Packages |
|---|---|
| Fetched | 1,138 |
| Small enough to try, and with code to load | 995 |
| **Proved** | **163** |
| Proved, and has functions of its own | 135 |

Among them are `ms`, `yallist`, `tldts-core`, `vfile-message` and `word-wrap`. The other 28 hold only data or names. Every package tried, with its version, its
hash and what stood in the way, is in [`results/2026-12-24.jsonl`](results/2026-12-24.jsonl).

A package was tried if it and everything it loads came to at most 400 files and 700,000 characters. Larger ones may work, but
nobody has tried them.

## What it doesn't show

- That the package is free of bugs, or does what it says.
- That it's safe to use. It can still give a wrong answer, use up memory or never finish.
- Anything about browsers. The claim is about Node.
- Anything about files that only its command-line programs use, or that you reach past its front door. Hail starts from the files that
  `exports`, `main`, `module` and `browser` name in `package.json`, and follows what they load.
- Anything about other releases. The result holds for the exact files that were read, with the releases of its dependencies that were read.

It may still write to the console.

## What you have to trust

- Node 24 and V8 themselves.
- [`library.json`](hail/library.json), the list of what in Node is harmless and how it may be used. It was gone through by hand.
- The rules in the two programs. The reasons for them are written in the code. No proof assistant has checked them, and nobody outside
  the project has reviewed them.

If you find a way past it, please [open an issue](https://github.com/RattleFive-Dev/RattleFive/issues). That's the most useful thing you can send us.

## Attacks

[`tests/attacks.py`](tests/attacks.py) has 248 small pieces of code that try to get out, such as reaching `fetch` through a name that's put
together while it runs. The prover and the checker each have to refuse every one of them.

```
python -m unittest discover -s tests -t .
```

Run it in this folder.

To repeat the results on a folder of npm archives: `python -m hail.many FOLDER OUT.jsonl`.

## License

Apache 2.0. See [LICENSE](../LICENSE).
