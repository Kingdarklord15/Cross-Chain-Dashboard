"""What each permission unlocks, how risky it is, and where it has a catch.

The call -> permission tables are Google's and Microsoft's own (see tools/build_catalog.py).
"""
from __future__ import annotations

import gzip
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data" / "catalog.json.gz"

# One scale for both vendors. Each step up costs three times as much as the one below, so the solver
# never trades one critical permission for "only" two high ones.
BASE = {1: 1.0, 2: 3.0, 3: 9.0, 4: 27.0}
LEVEL_NAME = {1: "low", 2: "moderate", 3: "high", 4: "critical"}
GOOGLE_TIER = {"non-sensitive": 1, "sensitive": 2, "restricted": 3}

# Permissions that Google or Microsoft accept for a call but that return less than the call normally does.
# The published tables can't express this, and swapping one in blindly would break the app.
LIMITED = {
    "google": [
        (r"^drive\.file$", "only covers files the person opens with the app"),  # often enough, see HINTS
        (r"^drive\.app(data|folder)$", "only covers the app's own hidden folder"),
        (r"^drive\.(metadata|meet|photos)", "doesn't allow reading the contents of ordinary files"),
        (r"^gmail\.metadata$", "shows headers but not message bodies"),
        (r"\.addons\.", "only works inside a Google add-on while it is open"),
        (r"^gmail\.send\.self$", "can only send to the person's own address"),
        (r"^calendar\.(app\.created|events\.(owned|public|freebusy))", "only covers some calendars or fields"),
        (r"^chat\.(app|import|bot|admin)", "only works for chat apps, imports or admins"),
        (r"^cloud-platform", "is a Google Cloud permission, not a Workspace one"),
    ],
    "microsoft": [
        (r"Selected", "only covers items an admin picks one by one"),
        (r"ReadBasic", "returns only basic fields"),
        (r"AppFolder", "only covers the app's own folder"),
        (r"OwnedBy|ManagedBy|Self|IdentityParentedBy", "only covers items the app itself created"),
        (r"^(AgentIdUser|DeviceManagement)", "is meant for device or agent management, not this kind of app"),
    ],
}

# Limited permissions worth asking the vendor about, because many apps do turn out to need no more.
HINTS = re.compile(r"^(drive\.file|gmail\.metadata|calendar\.(app\.created|events\.owned.*))$"
                   r"|Selected|ReadBasic|AppFolder")


@dataclass(frozen=True)
class Permission:
    name: str
    vendor: str
    text: str
    level: int
    estimated: bool          # True when the vendor publishes no level and ours is a rule of thumb
    weight: float
    limit: str | None        # why it can't simply stand in for a broader permission

    def as_dict(self) -> dict:
        return {"name": self.name, "text": self.text, "level": self.level, "level_name": LEVEL_NAME[self.level],
                "estimated": self.estimated, "weight": round(self.weight, 2), "limit": self.limit}


@dataclass
class Catalog:
    vendor: str
    permissions: dict[str, Permission]
    calls: dict[str, frozenset[str]]                     # call -> permissions, any one of which is enough
    verbs: dict[str, str]
    least: dict[str, frozenset[str]]                     # Microsoft's own "least privileged" answer
    unlocks: dict[str, frozenset[str]] = field(default_factory=dict)

    def weight(self, names) -> float:
        """Risk of holding this set. A permission that adds no call beyond another one adds no risk."""
        names = sorted(set(names) & self.permissions.keys(), key=lambda n: (-len(self.unlocks[n]), n))
        kept: list[str] = []
        for n in names:
            if not any(self.unlocks[n] <= self.unlocks[k] for k in kept) or not self.unlocks[n]:
                kept.append(n)
        return sum(self.permissions[n].weight for n in kept)


def access(name: str, vendor: str) -> int:
    """0 basic, 1 read, 2 write, 3 full control, read from the vendor's naming convention."""
    if vendor == "google":
        if name.endswith(("readonly", "freebusy", "metadata")) or name.endswith(".read"):
            return 1
        return 3 if name in {"https://mail.google.com/", "drive"} else 2
    if re.search(r"FullControl|Manage|AccessAsUser", name):
        return 3
    if re.search(r"Write|Send|Create|Delete|Edit|Submit|Invite|Enable", name):
        return 2
    return 0 if "ReadBasic" in name else 1


def reach(name: str, vendor: str) -> int:
    """0 the person's own data, 1 shared with them, 2 everything in the organisation."""
    if vendor == "google":
        return 2 if name.startswith("admin.") else 0
    return 2 if name.endswith(".All") else 1 if name.endswith(".Shared") else 0


def _google_level(name: str, tier: str | None) -> tuple[int, bool]:
    if tier:
        return GOOGLE_TIER[tier], False
    if name.startswith("admin.") or name.startswith("cloud-platform"):
        return (3 if name.endswith("readonly") else 4), True
    if name.startswith("gmail."):
        return 3, True
    if re.search(r"\.addons\.|app\.created|userinfo|freebusy|events\.public|settings\.readonly", name):
        return 1, True
    return 2, True


def _limit(name: str, vendor: str) -> str | None:
    return next((why for pattern, why in LIMITED[vendor] if re.search(pattern, name)), None)


@lru_cache
def load(vendor: str) -> Catalog:
    with gzip.open(DATA) as f:
        raw = json.load(f)[vendor]
    reads: dict[str, set[str]] = {n: set() for n in raw["permissions"]}
    writes = {n: 0 for n in raw["permissions"]}
    for call, c in raw["calls"].items():
        for p in c["any"]:
            reads[p].add(call)
            writes[p] += c["verb"] != "GET"
    breadth = {n: math.log1p(len(reads[n]) + 2 * writes[n]) for n in reads}
    top = max(breadth.values())
    permissions = {}
    for name, p in raw["permissions"].items():
        if vendor == "google":
            level, estimated = _google_level(name, p["tier"])
        else:
            level, estimated = (p["level"], False) if p["level"] else (3, True)
        factor = 1 + 0.5 * access(name, vendor) + 0.25 * reach(name, vendor) + 0.2 * breadth[name] / top
        permissions[name] = Permission(name, vendor, p["text"], level, estimated, BASE[level] * factor,
                                       _limit(name, vendor))
    return Catalog(
        vendor=vendor,
        permissions=permissions,
        calls={k: frozenset(c["any"]) for k, c in raw["calls"].items()},
        verbs={k: c["verb"] for k, c in raw["calls"].items()},
        least={k: frozenset(c["least"]) for k, c in raw["calls"].items() if c.get("least")},
        unlocks={n: frozenset(s) for n, s in reads.items()},
    )


def sources() -> dict:
    with gzip.open(DATA) as f:
        return json.load(f)["sources"]
