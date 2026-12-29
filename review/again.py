# SPDX-License-Identifier: Apache-2.0
"""Downloads one release that we've published a result for, tries it again and compares.

    python -m review.again quixote NAME VERSION
    python -m review.again hail NAME VERSION

The prover, the checker and the hash each have to come out as they're written in the results. The package's code is never run.
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
LANGUAGE = {"quixote": "python", "hail": "javascript"}


def recorded(tool, name, version, root=HERE):
    """The newest result that we've published for a release, with the file it's in, or (None, None)."""
    for file in sorted((root / tool / "results").glob("*.jsonl"), reverse=True):
        for line in file.read_text("utf-8").splitlines():
            r = json.loads(line)
            if r["name"].lower() == name.lower() and r["version"] == version:
                return r, file.name
    return None, None


def compare(old, new):
    """What differs: {field: [what we published, what came out now]}. A field that one side lacks isn't compared."""
    return {k: [old[k], new[k]] for k in ("proved", "prover", "checker", "sha256") if k in old and k in new and old[k] != new[k]}


def main(tool, name, version):
    sys.path[:0] = [str(HERE / "quixote"), str(HERE / "hail")]
    from nightly import reach
    old, file = recorded(tool, name, version)
    if not old:
        sys.exit("We haven't published a result for that release.")
    new = getattr(reach, LANGUAGE[tool])(name, version)
    off = compare(old, new)
    print(json.dumps({"published": file, "proved": new["proved"], "sha256": new.get("sha256"), "same": not off, **({"differs": off} if off else {})}, indent=1))
    if off:
        print("The packages it uses may have had new releases since then. That can change the answer too.")
    return bool(off)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in LANGUAGE:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
