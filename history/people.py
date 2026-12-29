"""The arithmetic of who works on what: accounts on one side, repositories on the other, and a link where an account has merged pull requests.

A link says that the public record has a merged pull request. It says nothing about direct commits, reviews or unmerged work, and a missing link
isn't someone leaving. Nothing here is a score of a person.
"""
import collections
import datetime

UTC = datetime.timezone.utc


def cutoff(month):
    """The end of a month: the first instant of the next one, UTC. A merge at exactly that instant belongs to the next month."""
    y, m = int(month[:4]), int(month[5:7])
    return int(datetime.datetime(y + m // 12, m % 12 + 1, 1, tzinfo=UTC).timestamp())


def month_of(t):
    return datetime.datetime.fromtimestamp(t, UTC).strftime("%Y-%m")


def months(first, last):
    out, (y, m) = [], (int(first[:4]), int(first[5:7]))
    while f"{y:04}-{m:02}" <= last:
        out.append(f"{y:04}-{m:02}")
        y, m = y + m // 12, m % 12 + 1
    return out


def bridges(links):
    """For each account, how many more separate groups of repositories there would be without it. `links` is {account: set of repositories}.
    One walk through the graph: a branch below an account that has no way around it is a group of its own once the account is gone."""
    graph = collections.defaultdict(list)
    for who, repos in links.items():
        for r in repos:
            graph["p", who].append(("r", r))
            graph["r", r].append(("p", who))
    seen, low, out = {}, {}, {}
    for root in graph:
        if root in seen:
            continue
        seen[root] = low[root] = len(seen)
        apart = collections.Counter()
        stack = [(root, None, iter(graph[root]))]
        while stack:
            v, parent, rest = stack[-1]
            for w in rest:
                if w not in seen:
                    seen[w] = low[w] = len(seen)
                    stack.append((w, v, iter(graph[w])))
                    break
                if w != parent:
                    low[v] = min(low[v], seen[w])
            else:
                stack.pop()
                if parent is not None:
                    low[parent] = min(low[parent], low[v])
                    if low[v] >= seen[parent]:
                        apart[parent] += 1
                if v[0] == "p":
                    out[v[1]] = apart[v] - (v == root)
    return out


def measure(merges, langs, least=1):
    """`merges` is {(account, repository): merged pull requests}, `langs` is {repository: set of package languages}. Returns {account: numbers} and the totals."""
    links, team, count = collections.defaultdict(set), collections.defaultdict(set), collections.Counter()
    for (who, repo), n in merges.items():
        if n >= least:
            links[who].add(repo)
            team[repo].add(who)
            count[who] += n
    apart = bridges(links)
    rows = {}
    for who, repos in links.items():
        others = set().union(*(team[r] for r in repos)) - {who}
        rows[who] = {"repos": len(repos), "merges": count[who], "co": len(others), "reach": len(set().union(*(langs.get(r, set()) for r in repos))), "bridges": apart[who]}
    e, d, r = sum(len(x) for x in links.values()), len(links), len(team)
    return rows, {"links": e, "accounts": d, "repos": r, "density": e / (d * r) if d and r else None}, links, team


def together(links, team, who):
    """How closely others work with an account: for each shared repository, 1 / (its accounts - 1), so a big project counts for little."""
    out, shared = collections.Counter(), collections.defaultdict(list)
    for r in links.get(who, ()):
        for other in team[r] - {who}:
            out[other] += 1 / (len(team[r]) - 1)
            shared[other].append(r)
    return [(o, round(w, 4), sorted(shared[o])) for o, w in sorted(out.items(), key=lambda x: (-x[1], x[0]))]
