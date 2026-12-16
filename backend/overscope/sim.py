"""A made-up company to demo and test on. No real person, app or vendor appears here.

Permissions and API calls are real (they must exist in the catalog); who uses what, and when, is invented.
Each person-app pair gets a hidden reason to stop using the app, and the recommender never sees that reason.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

TODAY = date(2026, 12, 16)
DEPARTMENTS = {"Engineering": 62, "Sales": 48, "Finance": 22, "Marketing": 28, "People": 14,
               "Support": 36, "Legal": 9, "Operations": 21}

G = "google"
M = "microsoft"


@dataclass(frozen=True)
class App:
    id: str
    name: str
    does: str
    vendor: str
    verified: bool
    rhythm: str                     # daily | weekly | monthly | quarterly | rare
    teams: dict[str, float]         # department -> share of people who connected it ("*" = everyone else)
    permissions: tuple[str, ...]
    calls: dict[str, float]         # API call -> average calls per active day
    story: str = ""                 # "" | trial | replaced | turned


MAIL = "https://mail.google.com/"
APPS = [
    App("notewell", "Notewell", "Meeting notes", G, True, "daily", {"Sales": .7, "Marketing": .5, "*": .3},
        ("calendar", "contacts", "drive"),
        {"calendar.events.list": 14, "calendar.events.get": 6}),
    App("slotpick", "Slotpick", "Meeting scheduler", G, True, "daily", {"Sales": .85, "People": .6, "*": .15},
        ("calendar", "contacts.readonly"),
        {"calendar.freebusy.query": 20, "calendar.events.insert": 3, "calendar.events.patch": 1}),
    App("inkform", "Inkform", "E-signatures", G, True, "weekly", {"Legal": .9, "Sales": .5, "People": .5, "*": .05},
        ("drive", MAIL),
        {"drive.files.get": 5, "drive.files.create": 2, "gmail.users.messages.send": 3}),
    App("pdfbench", "PDF Bench", "PDF converter", G, False, "rare", {"*": .3},
        ("drive", "gmail.readonly"),
        {"drive.files.get": 3, "drive.files.create": 2}, "trial"),
    App("pipeflow", "Pipeflow", "Sales CRM and email", G, True, "daily", {"Sales": .95, "Marketing": .25},
        ("gmail.modify", "calendar.events", "contacts"),
        {"gmail.users.messages.list": 40, "gmail.users.messages.get": 85, "gmail.users.messages.send": 9,
         "calendar.events.list": 8, "people.people.connections.list": 4}),
    App("oldcrm", "Leadbarn", "Sales CRM", G, True, "daily", {"Sales": .8},
        ("gmail.readonly", "contacts", "calendar.readonly"),
        {"gmail.users.messages.list": 30, "gmail.users.messages.get": 50, "people.people.connections.list": 3},
        "replaced"),
    App("closebook", "Closebook", "Month-end close", G, True, "monthly", {"Finance": .9},
        ("spreadsheets", "drive.readonly"),
        {"sheets.spreadsheets.values.get": 60, "sheets.spreadsheets.values.update": 25, "drive.files.list": 6}),
    App("boardpack", "Boardpack", "Quarterly board reports", G, True, "quarterly", {"Finance": .6, "Legal": .4},
        ("drive", "presentations", "spreadsheets"),
        {"drive.files.list": 8, "drive.files.get": 20, "slides.presentations.batchUpdate": 12,
         "sheets.spreadsheets.values.get": 30}),
    App("spendly", "Spendwise", "Expense claims", G, True, "monthly", {"Sales": .7, "Operations": .5, "*": .35},
        ("gmail.readonly", "userinfo.email"),
        {"gmail.users.messages.list": 4, "gmail.users.messages.get": 6}),
    App("taxgrove", "Taxgrove", "Quarterly tax filing", G, True, "quarterly", {"Finance": .5},
        ("drive.readonly", "spreadsheets"),
        {"drive.files.get": 15, "sheets.spreadsheets.values.get": 40}),
    App("mailmint", "Mailmint", "Newsletter builder", G, True, "weekly", {"Marketing": .8},
        ("gmail.compose", "contacts", "drive.readonly"),
        {"gmail.users.drafts.create": 4, "people.people.connections.list": 6}),
    App("sortbox", "Sortbox", "Inbox cleaner", G, False, "daily", {"*": .13},
        (MAIL, "contacts"),
        {"gmail.users.messages.list": 30, "gmail.users.messages.batchModify": 5, "gmail.users.labels.list": 2},
        "turned"),
    App("surveycat", "Surveycat", "Surveys", G, True, "weekly", {"People": .7, "Marketing": .5, "Support": .2},
        ("forms.body", "forms.responses.readonly", "spreadsheets", "drive"),
        {"forms.forms.create": 1, "forms.forms.responses.list": 12}),
    App("rotaplan", "Rotaplan", "Shift planning", G, True, "weekly", {"Support": .9, "Operations": .5},
        ("calendar", "admin.directory.user"),
        {"calendar.events.insert": 8, "calendar.events.list": 10, "directory.users.list": 2}),
    App("hirelane", "Hirelane", "Applicant tracking", G, True, "daily", {"People": .95, "Engineering": .2},
        ("gmail.modify", "calendar", "drive"),
        {"gmail.users.messages.send": 6, "gmail.users.messages.list": 12, "gmail.users.messages.get": 18,
         "calendar.events.insert": 2, "calendar.freebusy.query": 6, "drive.files.get": 4}),
    App("glyphdeck", "Glyphdeck", "Slide templates", G, False, "rare", {"Marketing": .6, "Sales": .4, "*": .12},
        ("presentations", "drive"),
        {"slides.presentations.get": 4, "slides.presentations.batchUpdate": 6}, "trial"),
    App("taskpond", "Taskpond", "To-do list", G, True, "daily", {"*": .22},
        ("tasks", "calendar.events"),
        {"tasks.tasks.list": 12, "tasks.tasks.insert": 3, "tasks.tasks.patch": 4}),
    App("diagramly", "Boxwire", "Diagrams", G, True, "weekly", {"Engineering": .7, "Operations": .3, "*": .08},
        ("drive.file",), {"drive.files.create": 2, "drive.files.get": 6, "drive.files.update": 5}),
    App("docsnap", "Docsnap", "Contract summaries", G, False, "weekly", {"Legal": .8, "Finance": .2},
        ("documents", "drive"), {"docs.documents.get": 9, "drive.files.list": 5}),
    App("chatpulse", "Chatpulse", "Team mood reports", G, False, "weekly", {"People": .4},
        ("chat.messages.readonly", "chat.spaces.readonly"),
        {"chat.spaces.list": 3, "chat.spaces.messages.list": 45}),
    App("orgscape", "Orgscape", "Org chart", G, True, "monthly", {"People": .5, "Operations": .2},
        ("admin.directory.user", "admin.directory.group"),
        {"directory.users.list": 5, "directory.groups.list": 2}),
    App("ticketfox", "Ticketfox", "Help desk", G, True, "daily", {"Support": .97, "Engineering": .15},
        ("gmail.modify", "contacts.readonly"),
        {"gmail.users.messages.list": 50, "gmail.users.messages.get": 70, "gmail.users.messages.send": 22,
         "gmail.users.messages.modify": 20, "people.people.connections.list": 3}),
    App("scanpal", "Scanpal", "Receipt scanner", G, False, "rare", {"*": .16},
        ("drive", "spreadsheets"), {"drive.files.create": 3}, "trial"),
    App("quillcheck", "Quillcheck", "Grammar checker", G, True, "daily", {"Marketing": .7, "*": .25},
        ("documents", "gmail.compose"), {"docs.documents.get": 12, "docs.documents.batchUpdate": 8}),
    # Finance and Legal also run Microsoft 365
    App("ledgerlink", "Ledgerlink", "Accounting sync", M, True, "daily", {"Finance": .8},
        ("Files.ReadWrite.All", "User.Read.All", "Mail.Read"),
        {"GET /me/drive/root/children": 10, "GET /me": 4}),
    App("casefile", "Casefile", "Matter management", M, True, "daily", {"Legal": 1.0},
        ("Mail.ReadWrite", "Files.ReadWrite.All", "Calendars.ReadWrite"),
        {"GET /me/messages": 25, "GET /me/events": 8, "POST /me/events": 1}),
    App("auditvault", "Auditvault", "Audit evidence", M, True, "quarterly", {"Finance": .55, "Legal": .5},
        ("Sites.ReadWrite.All", "User.Read"),
        {"GET /sites/{id}/lists": 6, "GET /me": 1}),
    App("minutely", "Minutely", "Teams meeting minutes", M, False, "weekly", {"Finance": .5, "Legal": .6},
        ("Chat.ReadWrite", "Calendars.ReadWrite", "Mail.Send"),
        {"GET /me/events": 6, "GET /me/chats": 4}),
]
BY_ID = {a.id: a for a in APPS}

FIRST = ("Aarav Aditi Amara Anika Arjun Bea Callum Chidi Clara Dev Diya Elif Emeka Esther Farah Felix Gita Hana Hugo "
         "Ines Ishaan Jaya Jonas Kabir Kavya Leila Lucia Mateo Meera Mina Nadia Nikhil Noor Omar Owen Pia Priya Rafael "
         "Rhea Rohan Ruth Sana Sofia Tara Theo Uma Vikram Wen Yara Zain").split()
LAST = ("Abara Acosta Bansal Brandt Chopra Costa Das Diaz Eze Fischer Ghosh Haddad Iyer Jansen Joshi Kaur Keller Khan "
        "Lindqvist Malik Mehta Moreau Nair Novak Okafor Osei Park Patel Quinn Rao Reyes Sato Sethi Silva Tan Varga "
        "Verma Walsh Yilmaz Zhou").split()


@dataclass
class Org:
    """Arrays the recommender works on. `active[g, d]` is True if grant g was used on day d."""
    people: list[dict]
    person: np.ndarray
    app: np.ndarray
    dept: np.ndarray
    start: np.ndarray       # day index the grant was given
    active: np.ndarray
    left: np.ndarray        # day each person left, or a day beyond the end
    n_apps: int
    turned_day: int


def _calendar(days: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    dates = [TODAY - timedelta(days=days - 1 - i) for i in range(days)]
    work = np.array([d.weekday() < 5 for d in dates])
    month_end = np.array([d.day >= 27 or d.day <= 4 for d in dates])
    quarter_end = np.array([(d.month % 3 == 0 and d.day >= 22) or (d.month % 3 == 1 and d.day <= 12) for d in dates])
    return work, month_end, quarter_end


def generate(seed: int = 7, days: int = 400) -> Org:
    rng = np.random.default_rng(seed)
    work, month_end, quarter_end = _calendar(days)
    depts = list(DEPARTMENTS)
    people, used_names = [], set()
    for dept, n in DEPARTMENTS.items():
        for _ in range(n):
            while (name := f"{rng.choice(FIRST)} {rng.choice(LAST)}") in used_names:
                pass
            used_names.add(name)
            people.append({"name": name, "email": name.lower().replace(" ", ".") + "@tidewell.example", "dept": dept})
    n_people = len(people)
    left = np.where(rng.random(n_people) < 0.07, rng.integers(days // 4, days, n_people), days + 999)
    keenness = rng.beta(5, 2, n_people)                     # some people use everything more than others
    replaced_day = days - int(rng.integers(90, 200))
    turned_day = days - 9

    person, app, start, rows = [], [], [], []
    for ai, a in enumerate(APPS):
        for pi, p in enumerate(people):
            if rng.random() > a.teams.get(p["dept"], a.teams.get("*", 0.0)):
                continue
            s = int(rng.integers(0, days - 25)) if a.story == "trial" or rng.random() < .55 else 0
            if s >= left[pi]:
                continue
            rate = {"daily": .8, "weekly": .24, "monthly": .5, "quarterly": .4, "rare": .05}[a.rhythm] * keenness[pi]
            p_use = np.full(days, rate) * work
            if a.rhythm == "monthly":
                p_use *= np.where(month_end, 1, .03)
            if a.rhythm == "quarterly":
                p_use *= np.where(quarter_end, 1, .004)
            end = days + 999
            # Why people stop. None of this is visible to the model, only its effect on usage.
            if a.story == "trial" and rng.random() < .75:
                end = s + int(rng.integers(1, 21))
                p_use[s:min(end, days)] = np.maximum(p_use[s:min(end, days)], .35)
            elif a.story == "replaced":
                end = replaced_day + int(rng.normal(0, 14)) if rng.random() < .9 else end
            elif rng.random() < .22:
                end = int(rng.integers(s + 5, days + 120))  # drifted away
            alive = np.arange(days)
            mask = (alive >= s) & (alive < min(end, left[pi]))
            # Life gets in the way: long leave now and then, and a few people come back to an app they dropped.
            if rng.random() < .12:
                gap = int(rng.integers(0, days))
                mask &= ~((alive >= gap) & (alive < gap + int(rng.integers(25, 70))))
            if end < days and rng.random() < .06:
                mask |= (alive >= min(end + int(rng.integers(20, 120)), days)) & (alive < left[pi])
            use = (rng.random(days) < p_use) & mask
            use[s] = True
            person.append(pi); app.append(ai); start.append(s); rows.append(use)
    return Org(people, np.array(person), np.array(app), np.array([depts.index(people[i]["dept"]) for i in person]),
               np.array(start), np.array(rows), left, len(APPS), turned_day)


TURNED_CALLS = {"gmail.users.messages.get": 900, "gmail.users.messages.attachments.get": 160}


def usage_rows(org: Org, since: int, seed: int = 7):
    """Per grant, per day, per API call: (grant index, day index, call, count, bytes)."""
    rng = np.random.default_rng(seed + 1)
    g_idx, d_idx = np.nonzero(org.active)
    for g, d in zip(g_idx.tolist(), d_idx.tolist()):
        if d < since:
            continue
        a = APPS[org.app[g]]
        calls = dict(a.calls)
        if a.story == "turned" and d >= org.turned_day:
            calls |= TURNED_CALLS
        for call, mean in calls.items():
            n = int(rng.poisson(mean))
            if n:
                heavy = call.endswith((".get", "messages", "children"))
                yield g, d, call, n, n * int(rng.integers(4000, 30000) if heavy else rng.integers(200, 2500))
