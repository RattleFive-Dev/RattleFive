"""Turns wheels into {module: (source, is_package)}, which is all that the prover and the checker look at. Nothing is unpacked to disk or run."""
import re

from . import archive

SKIP = re.compile(r"(^|\.)(tests?|testing|docs|examples|conftest|setup|__main__)(\.|$)")       # not what other code imports
COMPILED = (".so", ".pyd", ".pyc", ".dll", ".dylib")


class Wheel:
    def __init__(self, data):
        files = archive.read(data, lambda p: p.endswith((".py", "/METADATA")))
        self.modules, self.stops, about = {}, [], ""
        for p, b in files.items():
            top, name = p.split("/")[0], p.rsplit("/", 1)[-1]
            if top.endswith(".dist-info"):
                if name == "METADATA" and b is not None:
                    about = b.decode("utf-8", "replace")
                continue
            if p.endswith(".pth"):
                self.stops.append("has a .pth file, which Python reads every time it starts")
            if top.endswith(".data"):                                # pip puts these next to the package, or somewhere else on the computer
                if p.split("/")[1:2] != ["scripts"] and p.endswith((".py", ".pth", *COMPILED)):
                    self.stops.append("keeps code in its .data folder, which isn't read here")
                continue
            if p.endswith(COMPILED) and "__pycache__" not in p:
                self.modules[p.split(".")[0].replace("/", ".")] = (None, False)
        for p, b in files.items():
            if not p.endswith(".py") or p.split("/")[0].endswith((".dist-info", ".data")):
                continue
            n = p[:-3].replace("/", ".")
            package = n.endswith(".__init__")
            try:
                source = b.decode("utf-8-sig") if b is not None else None
            except UnicodeDecodeError:
                source = None
            self.modules[n[:-9] if package else n] = (source, package)
        field = lambda k: next((x[1].strip() for x in [line.split(":", 1) for line in about.split("\n\n")[0].splitlines()] if len(x) == 2 and x[0] == k), "?")
        self.name, self.version = field("Name"), field("Version")

    def importable(self, world):
        """The modules that the claim is about."""
        return [n for n in self.modules if world.get(n) is self.modules[n] and not SKIP.search(n)]


def join(wheels):
    """Every wheel's modules together. Where two have a module of the same name, the first one counts."""
    world = {}
    for w in wheels:
        for n, m in w.modules.items():
            world.setdefault(n, m)
    for n in list(world):
        while "." in n:
            n = n.rpartition(".")[0]
            world.setdefault(n, ("", True))                          # a folder without an __init__.py
    return world
