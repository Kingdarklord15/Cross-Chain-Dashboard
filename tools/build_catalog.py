"""Build backend/data/catalog.json.gz from Google's and Microsoft's own published tables.

    pip download --no-deps google-api-python-client -d src/
    git clone --depth 1 https://github.com/microsoftgraph/microsoft-graph-devx-content src/msgraph
    python tools/build_catalog.py src/google_api_python_client-*.whl src/msgraph

For every API call the catalog records which permissions are accepted (any ONE of them is enough).
Nothing here is written by hand except SENSITIVITY, which is copied from Google's scope pages.
"""
from __future__ import annotations

import gzip
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "backend" / "data" / "catalog.json.gz"

GOOGLE_APIS = [
    "gmail.v1", "drive.v3", "calendar.v3", "sheets.v4", "docs.v1", "slides.v1", "forms.v1",
    "people.v1", "tasks.v1", "chat.v1", "meet.v2", "keep.v1", "classroom.v1", "script.v1",
    "admin.directory_v1", "admin.reports_v1",
]
PREFIX = "https://www.googleapis.com/auth/"

# Google's published sensitivity tiers. Sources (read December 2026), all on developers.google.com/workspace:
#   gmail/api/auth/scopes · drive/api/guides/api-specific-auth · sheets/api/scopes · chat/authenticate-authorize
SENSITIVITY = {
    "non-sensitive": """gmail.addons.current.action.compose gmail.addons.current.message.action gmail.labels
        drive.appdata drive.appfolder drive.install drive.file chat.bot""",
    "sensitive": """gmail.addons.current.message.metadata gmail.addons.current.message.readonly gmail.send
        drive.apps.readonly spreadsheets spreadsheets.readonly
        chat.spaces chat.spaces.create chat.spaces.readonly chat.memberships chat.memberships.app
        chat.memberships.readonly chat.messages.create chat.messages.reactions chat.messages.reactions.create
        chat.messages.reactions.readonly chat.users.readstate chat.users.readstate.readonly
        chat.admin.spaces.readonly chat.admin.spaces chat.admin.memberships.readonly chat.admin.memberships
        chat.app.spaces chat.app.spaces.readonly chat.app.spaces.create chat.app.memberships
        chat.app.memberships.readonly chat.customemojis chat.customemojis.readonly chat.users.spacesettings
        chat.users.sections chat.users.sections.readonly""",
    "restricted": """https://mail.google.com/ gmail.readonly gmail.compose gmail.insert gmail.modify
        gmail.metadata gmail.settings.basic gmail.settings.sharing
        drive drive.readonly drive.activity drive.activity.readonly drive.meet.readonly drive.metadata
        drive.metadata.readonly drive.scripts
        chat.delete chat.import chat.messages chat.messages.readonly chat.app.messages.readonly
        chat.admin.delete chat.app.delete""",
}
TIER = {name: tier for tier, names in SENSITIVITY.items() for name in names.split()}


def short(scope: str) -> str:
    return scope.removeprefix(PREFIX)


def google(wheel: Path) -> tuple[dict, dict, dict]:
    perms: dict[str, dict] = {}
    calls: dict[str, dict] = {}
    revisions = {}
    z = zipfile.ZipFile(wheel)
    for api in GOOGLE_APIS:
        doc = json.loads(z.read(f"googleapiclient/discovery_cache/documents/{api}.json"))
        revisions[api] = doc["revision"]
        for scope, meta in doc["auth"]["oauth2"]["scopes"].items():
            perms.setdefault(short(scope), {"text": meta["description"], "tier": TIER.get(short(scope))})

        def walk(node: dict) -> None:
            for m in node.get("methods", {}).values():
                calls[m["id"]] = {"verb": m["httpMethod"], "any": sorted({short(s) for s in m["scopes"]})}
            for child in node.get("resources", {}).values():
                walk(child)

        walk(doc)
    return perms, calls, revisions


def microsoft(repo: Path) -> tuple[dict, dict]:
    table = json.loads((repo / "permissions/new/permissions.json").read_text("utf-8"))["permissions"]
    perms: dict[str, dict] = {}
    accepts: dict[tuple[str, str], set[str]] = defaultdict(set)
    least: dict[tuple[str, str], set[str]] = defaultdict(set)
    needs_more: set[tuple[str, str]] = set()
    for name, p in table.items():
        scheme = p["schemes"].get("DelegatedWork")
        if not scheme:
            continue
        perms[name] = {"text": scheme.get("adminDescription", scheme.get("adminDisplayName", "")).strip(), "level": scheme.get("privilegeLevel")}
        for ps in p.get("pathSets", []):
            if "DelegatedWork" not in ps["schemeKeys"]:
                continue
            for path, note in ps["paths"].items():
                for verb in ps["methods"]:
                    key = (verb, path)
                    accepts[key].add(name)
                    for part in note.split(";"):
                        k, _, v = part.partition("=")
                        if k == "least" and "DelegatedWork" in v.split(","):
                            least[key].add(name)
                        if k == "AlsoRequires":
                            needs_more.add(key)
    # Calls that need two permissions at once don't fit "any one of these is enough", so they are left out.
    calls = {
        f"{verb} {path}": {"verb": verb, "any": sorted(names), "least": sorted(least[(verb, path)])}
        for (verb, path), names in accepts.items() if (verb, path) not in needs_more
    }
    return perms, calls


def main() -> None:
    g_perms, g_calls, revisions = google(Path(sys.argv[1]))
    m_perms, m_calls = microsoft(Path(sys.argv[2]))
    catalog = {
        "sources": {
            "google": {"package": Path(sys.argv[1]).name, "revisions": revisions},
            "microsoft": {"repo": "microsoftgraph/microsoft-graph-devx-content",
                          "commit": sys.argv[3] if len(sys.argv) > 3 else None},
        },
        "google": {"permissions": g_perms, "calls": g_calls},
        "microsoft": {"permissions": m_perms, "calls": m_calls},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(OUT, "wb", mtime=0) as f:
        f.write(json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode())
    for v in ("google", "microsoft"):
        print(v, len(catalog[v]["permissions"]), "permissions,", len(catalog[v]["calls"]), "calls")
    print(OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
