# The Rattle compiler

Rattle 5 uses Anthropic's [Rattle](https://github.com/anthropics/rattle) compiler, unmodified, built from source at
commit [`3237c1496`](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56).

We built it on 22 December 2026 with `build.sh` on a standard GitHub-hosted runner, in 4 hours 5 minutes. The last two
stages, where the compiler builds itself, came out byte for byte the same. The result's SHA-256 is the one that other
people's builds of this commit report:

```
f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0
```

It is an x86-64 Linux program that needs AVX2. At 112 MB it is too big for the repo, so it is under Releases.

| File | What it does |
|---|---|
| `build.sh FOLDER` | Builds the compiler from source. Actions → Build the compiler runs it on GitHub. |
| `check.sh COMPILER CRATE FOLDER` | Has the compiler check one of the crates in `crates/`. It stops if the compiler's SHA-256 is wrong. |
| `crates/` | For each crate: the version, the SHA-256 of its download and the Bazel target |

Actions → Check crates with Rattle runs `check.sh` on GitHub, and the logs are there. Rattle's README says the compiler itself isn't verified, and that
Rattle isn't security audited.
