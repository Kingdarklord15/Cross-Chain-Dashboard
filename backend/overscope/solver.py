"""Smallest-risk set of permissions that still allows every call an app was seen making.

Each call is satisfied by any one of several permissions, so this is weighted set cover. The general problem
is NP-hard, but after two standard reductions real apps leave only a handful of choices, and branch and bound
finishes exactly. `greedy` is the textbook approximation; tests use it and brute force as cross-checks.
"""
from __future__ import annotations

from dataclasses import dataclass

from .catalog import HINTS, Catalog

# Swapping a permission makes people approve the app again. Prefer one already held unless the alternative is
# clearly less risky, and don't suggest a change at all unless it removes a real share of the risk.
HELD_DISCOUNT = 0.9
MIN_GAIN = 0.15
# Needed to sign in. Signing in leaves no API call in the log, so "never used" would be wrong.
SIGN_IN = {"openid", "email", "profile", "offline_access", "userinfo.email", "userinfo.profile", "User.Read"}


@dataclass(frozen=True)
class Plan:
    keep: tuple[str, ...]        # already held, still needed
    add: tuple[str, ...]         # narrower permission to ask for instead
    drop: tuple[str, ...]        # held, no longer needed
    before: float
    after: float
    covers: dict[str, str]       # call -> the permission in the plan that allows it
    narrower: dict[str, str]     # limited permission that might do -> its catch
    unmapped: tuple[str, ...]    # calls we can't place; if any, the plan must not be acted on

    @property
    def changes(self) -> bool:
        return bool(self.drop) and not self.unmapped and self.after < self.before * (1 - MIN_GAIN)


def candidates(cat: Catalog, call: str, held: frozenset[str]) -> frozenset[str]:
    """Permissions we'd trust to allow this call.

    A limited permission (say, drive.file) counts only when it is the only kind the app holds for the call:
    then the app demonstrably gets by on it. Otherwise we can't tell from the log whether it would be enough.
    """
    accepted = cat.calls[call]
    full = frozenset(p for p in accepted if not cat.permissions[p].limit)
    mine = accepted & held
    if mine and not (mine & full):
        return full | mine
    return full or accepted


def minimum_cover(options: list[frozenset[str]], cost: dict[str, float]) -> tuple[float, frozenset[str]]:
    """Exact weighted set cover. `options[i]` are the permissions that satisfy requirement i."""
    # Reduction 1: if one requirement's options contain another's, satisfying the tighter one is enough.
    unique = sorted(set(options), key=len)
    needs = [o for i, o in enumerate(unique) if not any(u <= o for u in unique[:i])]
    # Reduction 2: drop a permission when a cheaper (or equal) one satisfies everything it does.
    sat = {p: frozenset(i for i, o in enumerate(needs) if p in o) for o in needs for p in o}
    order = sorted(sat, key=lambda p: (cost[p], -len(sat[p]), p))
    keep: list[str] = []
    for p in order:
        if not any(sat[p] <= sat[q] for q in keep):
            keep.append(p)
    needs = [o & frozenset(keep) for o in needs]

    best_cost, best = greedy(needs, cost)

    def bound(open_: frozenset[int]) -> float:
        # Requirements with no permission in common each need their own, so their cheapest options add up.
        total, used = 0.0, set()
        for i in sorted(open_, key=lambda i: -min(cost[p] for p in needs[i])):
            if not (needs[i] & used):
                total += min(cost[p] for p in needs[i])
                used |= needs[i]
        return total

    def search(open_: frozenset[int], chosen: frozenset[str], spent: float) -> None:
        nonlocal best_cost, best
        if not open_:
            if spent < best_cost - 1e-12:
                best_cost, best = spent, chosen
            return
        if spent + bound(open_) >= best_cost - 1e-12:
            return
        tightest = min(open_, key=lambda i: (len(needs[i]), i))
        for p in sorted(needs[tightest], key=lambda p: (cost[p], p)):
            search(open_ - sat[p], chosen | {p}, spent + cost[p])

    search(frozenset(range(len(needs))), frozenset(), 0.0)
    return best_cost, best


def greedy(needs: list[frozenset[str]], cost: dict[str, float]) -> tuple[float, frozenset[str]]:
    open_, chosen = set(range(len(needs))), set()
    while open_:
        p = min({p for i in open_ for p in needs[i]},
                key=lambda p: (cost[p] / sum(p in needs[i] for i in open_), p))
        chosen.add(p)
        open_ -= {i for i in open_ if p in needs[i]}
    return sum(cost[p] for p in chosen), frozenset(chosen)


def plan(cat: Catalog, held: set[str] | frozenset[str], calls: set[str] | frozenset[str]) -> Plan:
    held = frozenset(held)
    known = sorted(c for c in calls if c in cat.calls)
    unmapped = tuple(sorted(c for c in calls if c not in cat.calls))
    opts = {c: candidates(cat, c, held) for c in known}
    cost = {p: cat.permissions[p].weight * (HELD_DISCOUNT if p in held else 1.0) for o in opts.values() for p in o}
    chosen = minimum_cover(list(opts.values()), cost)[1] if known else frozenset()
    # Sign-in permissions, and any with no entry in the call tables, can't be judged from calls: leave them.
    silent = frozenset(p for p in held if p in SIGN_IN or not cat.unlocks.get(p))
    target = chosen | silent
    covers = {c: min(opts[c] & chosen, key=lambda p: (cost[p], p)) for c in known}
    narrower = {}
    for p in chosen:
        mine = [c for c in known if covers[c] == p]
        shared = frozenset.intersection(*(cat.calls[c] for c in mine)) if mine else frozenset()
        for q in shared:
            perm = cat.permissions[q]
            if perm.limit and HINTS.search(q) and q not in target and perm.weight < 0.85 * cat.permissions[p].weight:
                narrower[q] = perm.limit
    return Plan(
        keep=tuple(sorted(held & target)), add=tuple(sorted(target - held)), drop=tuple(sorted(held - target)),
        before=cat.weight(held), after=cat.weight(target), covers=covers,
        narrower=dict(sorted(narrower.items(), key=lambda kv: cat.permissions[kv[0]].weight)[:2]),
        unmapped=unmapped,
    )
