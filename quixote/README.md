# Quixote

Quixote reads a Python package and tries to prove one thing about it: that it can't reach outside itself. No network, no files, no other
programs and no environment variables.

It's part of [Rattle Five](https://rattlefive.com), which uses [Rattle](https://github.com/anthropics/rattle) to verify Rust crates. Rattle
only works on Rust, so Quixote asks a question that fits Python. Its sibling for JavaScript is [Hail](../hail).

Independent project. Not affiliated with or endorsed by Anthropic. It has nothing to do with the packages called `quixote` on PyPI and npm.

## What "proved" means

> Importing the package, and calling anything in it with any arguments, can't use the network, files, other programs or environment
> variables, unless the code calling it hands it something that can.

A package is proved only when two programs both say so. They were written separately and share one list, of the parts of Python that
are safe to use:

1. **The prover** ([`prover.py`](quixote/prover.py)) reads the source. It works out what every name stands for and refuses anything that isn't
   known to be harmless.
2. **The checker** ([`checker.py`](quixote/checker.py)) doesn't look at the prover's answer. It has Python compile the source, without running
   it, and goes through the instructions that Python would follow.

Both follow everything that the package imports, through every other package it uses. If one of them can't tell, the answer is no.

## Try it

You need Python 3.11, because the checker reads that version's instructions. There's nothing else to install.

```
git clone https://github.com/RattleFive-Dev/RattleFive
cd RattleFive/quixote
python -m quixote base58
```

```
base58 2.2.0: proved
Importing it, and calling anything in it, can't use the network, files, other programs or environment variables,
unless the code calling it hands it something that can. Two separate programs agree.
Modules: 1. Read: base58 2.2.0.
```

`python -m quixote base58==2.1.1` checks one release, and `python -m quixote one.whl other.whl` checks wheels that you already have. Add
`--json` for an answer that programs can read. The package's code is never run.

"Not proved" doesn't mean that something is wrong. `requests` isn't proved, because its job is to use the network.

## Results so far

Tried on 24 December 2026 on packages from the most downloaded ones on PyPI:

| | Packages |
|---|---|
| Fetched | 2,861 |
| Small enough to try | 984 |
| **Proved** | **77** |
| Proved, and has functions of its own | 60 |

Among them are `geographiclib`, `diff-match-patch`, `tomli`, `reedsolo` and `base58`. The other 17 hold only data or names. Every package tried, with its
version, its hash and what stood in the way, is in [`results/2026-12-24.jsonl`](results/2026-12-24.jsonl).

A package was tried if it and everything it may bring in came to at most 40 modules and 600,000 characters. Larger ones may
work, but nobody has tried them.

## What it doesn't show

- That the package is free of bugs, or does what it says.
- That it's safe to use. It can still give a wrong answer, use up memory or never finish.
- Anything about its tests, docs, `__main__` files or command-line scripts. Those are left out.
- Anything about other releases. The result holds for the exact files that were read, with the releases of its dependencies that were read.

`print` and warnings may still write to the screen.

## What you have to trust

- Python 3.11 itself.
- [`library.py`](quixote/library.py), the list of what in Python's standard library is harmless. It was gone through by hand, with help from
  [`tools/trusted.py`](tools/trusted.py) and [`tools/walk.py`](tools/walk.py).
- The rules in the two programs. The reasons for them are written in the code. No proof assistant has checked them, and nobody outside
  the project has reviewed them.

If you find a way past it, please [open an issue](https://github.com/RattleFive-Dev/RattleFive/issues). That's the most useful thing you can send us.

## Attacks

[`tests/attacks.py`](tests/attacks.py) has 181 small pieces of code that try to get out, such as reaching `eval` through a text that's put together
while it runs. The prover and the checker each have to refuse every one of them.

```
python -m unittest discover -s tests -t .
```

Run it in this folder.

To repeat the results on a folder of wheels: `python -m quixote.many FOLDER OUT.jsonl`.

## License

Apache 2.0. See [LICENSE](../LICENSE).
