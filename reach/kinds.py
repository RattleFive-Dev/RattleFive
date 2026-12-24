"""What a package can reach, and the answer that follows from it. Both languages use these."""

# in the order they are shown
KINDS = {
    "install": "Runs code when it's installed",
    "network": "Uses the network",
    "programs": "Starts other programs",
    "code": "Runs code it puts together as it goes",
    "env": "Reads environment variables",
    "files": "Reads or writes files",
    "storage": "Reads what the browser stores",
    "host": "Looks up details of the computer",
    "native": "Contains or loads compiled code, which this check can't read",
    "hidden": "Does something this check can't follow",
}
UNREADABLE = ("native", "hidden")
RESULTS = ("flagged", "reaches", "unclear", "leans", "closed")
MOST_PLACES = 5          # places kept for each kind


class Found:
    """Collects what was found and where."""

    def __init__(self):
        self.reach, self.flags, self.packages = {}, [], {}

    def add(self, kind, what, path, line=None):
        e = self.reach.setdefault(kind, {"count": 0, "places": []})
        e["count"] += 1
        if len(e["places"]) < MOST_PLACES and all(p["what"] != what for p in e["places"]):
            e["places"].append({"what": what[:80], "path": path[:200], "line": line})

    def flag(self, title, path, line=None):
        if all((f["title"], f["path"]) != (title, path) for f in self.flags) and len(self.flags) < 20:
            self.flags.append({"title": title, "path": path[:200], "line": line})

    def package(self, name, path, line=None):
        self.packages.setdefault(name, {"path": path[:200], "line": line})


def result_of(reach, flags, packages):
    """flagged, reaches, unclear, leans (its own code reaches nothing, but it uses other packages) or closed."""
    if flags:
        return "flagged"
    if any(k not in UNREADABLE for k in reach):
        return "reaches"
    if reach:
        return "unclear"
    return "leans" if packages else "closed"
