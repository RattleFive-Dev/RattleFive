# Reviewing Quixote and Hail

**Status: nobody outside this project has reviewed Quixote or Hail yet.** When a review is finished and its author agrees, it will be listed here, whatever it says.

Quixote (Python) and Hail (JavaScript) each try to prove that a package can't use the network, files, other programs or environment variables. This page is for
anyone who wants to find out whether they're right.

## The claim to break

> Importing the package, and calling anything in it with any arguments, can't use the network, files, other programs or environment variables, unless the code
> calling it hands it something that can.

For Hail, loading in Node takes the place of importing, and reading `NODE_ENV` is allowed. A package counts as proved only if two programs, the prover and the
checker, both say so. **One package that both pass and that still gets out is enough to break the claim.** A package that is refused though it's harmless isn't a break.

## What to read

| | Quixote | Hail |
|---|---|---|
| The prover | [`prover.py`](../quixote/quixote/prover.py) reads the source | [`prover.cjs`](../hail/hail/prover.cjs) reads the source |
| The checker | [`checker.py`](../quixote/quixote/checker.py) reads Python's instructions | [`checker.py`](../hail/hail/checker.py) reads V8's instructions |
| **Shared by both programs** | [`library.py`](../quixote/quixote/library.py) | [`library.json`](../hail/hail/library.json) |
| Attacks that have to be refused | [`attacks.py`](../quixote/tests/attacks.py), 181 | [`attacks.py`](../hail/tests/attacks.py), 248 |
| Runs with | Python 3.11 | Node 24 and Python 3.11 |

The shared list is the weakest place: a mistake there gets past both programs at once.

## What you have to trust

- The language itself: Python 3.11, or Node 24 and V8. A bug in one of them is outside the claim.
- The shared list of what is harmless. It was gone through by hand.
- The rules in both programs. The reasons are written in the code. No proof assistant has checked them.
- That a package is run the way its files say. Tests, command-line programs, tracing, debuggers and code that changes the language from outside are left out.

## Small examples

`python -m review.examples` puts these through both programs and says what came out. It takes a few seconds and downloads nothing.

| Package | Should be proved |
|---|---|
| Works out a square root | yes |
| Keeps numbers in a class | yes |
| Opens a file | no |
| Gets `eval` by putting its name together while it runs | no |
| Finds `os` through another module's names | no |

## Repeat what we did

```
git clone https://github.com/RattleFive-Dev/RattleFive && cd RattleFive
git rev-parse HEAD                                          # write this down: it says exactly what you reviewed
(cd quixote && python -m unittest discover -s tests -t .)
(cd hail && python -m unittest discover -s tests -t .)      # about two minutes
python -m review.examples
python -m review.again quixote base58 2.2.0                 # downloads one release and tries it again, and compares it with our result
```

## Checklist

- [ ] The commit you read, your computer's system, and the versions of Python and Node
- [ ] Every entry in the shared list: can it reach outside, or hand back something that can?
- [ ] Names: can a package reach something that neither program followed? (`__getattr__`, descriptors, prototypes, getters, `Proxy`)
- [ ] Text that becomes code, and text that becomes a name
- [ ] What the caller hands in: is it really only the caller's?
- [ ] Imports: files that are found at run time, installed some other way, or replaced by another package
- [ ] Do the prover and checker share a wrong assumption outside the list?
- [ ] Ten packages from our results, picked by you, run again
- [ ] One new attack in each of the areas above

Write down what you tried even where nothing broke. That's worth as much to a reader as a break.

## Sending it

Open an [issue](https://github.com/RattleFive-Dev/RattleFive/issues). If a package that people use gets past both programs, say so there without the details
and we'll agree on how to send them. Say if you were paid, and by whom.
