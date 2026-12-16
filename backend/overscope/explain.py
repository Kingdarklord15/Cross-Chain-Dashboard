"""One-paragraph explanations.

The template always works. If a language model is configured it may write a friendlier version, but the text is
shown only when every number, permission and person in it can be found in the evidence. Otherwise the template stays.

    LLM_BASE_URL  any OpenAI-compatible server, e.g. http://localhost:11434/v1 for Ollama
    LLM_MODEL     e.g. qwen2.5:7b
    LLM_API_KEY   optional
"""
from __future__ import annotations

import json
import os
import re

import httpx

WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen twenty").split()


def people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


def listed(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def template(kind: str, app: dict, e: dict) -> str:
    name = app["name"]
    if kind == "investigate":
        what = listed(f"{c['call']} ({c['calls']:,} times)" for c in e["new_calls"])
        return (f"{name} changed what it does on {e['since']}. It started calling {what}, which it had not used in the "
                f"90 days before, and now moves {e['mb_per_day_now']} MB a day instead of {e['mb_per_day_before']} MB. "
                f"{people(e['people']).capitalize()} gave it access.")
    if kind == "revoke":
        gs = e["grants"]
        quiet = sorted(g["days_since_use"] for g in gs)[len(gs) // 2]
        one = len(gs) == 1
        text = (f"{len(gs)} of the {people(e['people'])} who connected {name} {'is' if one else 'are'} unlikely to need it "
                f"in the next 90 days. ")
        text += f"They last used it {quiet} days ago or earlier." if one else \
            f"At least half of them have not used it for {quiet} days or more."
        using, total = sum(g["similar_using"] for g in gs), sum(g["similar_total"] for g in gs)
        if total:
            text += f" Among colleagues with similar app habits, {round(100 * using / total)}% used it in the last 90 days."
        return text
    work = f"Everything {name} did in {e['watched_days']} days would also work with "
    if e["add"]:
        return work + f"{listed([*e['keep'], *e['add']])}. It holds {listed([*e['keep'], *e['drop']])}."
    return work + f"{listed(e['keep'])} alone. It never needed {listed(e['drop'])}."


def _strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (str(k), *_strings(v))]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings(v)]
    return [str(value)]


def check(text: str, evidence: dict, allowed: str) -> str | None:
    """Return why the text can't be trusted, or None if every checkable claim is in the evidence."""
    if not 40 <= len(text) <= 700:
        return "wrong length"
    source = " ".join([allowed, *_strings(evidence)])
    known = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", source)}
    known |= {float(len(v)) for v in evidence.values() if isinstance(v, (list, tuple, dict))}
    # Permission and call names first: they contain dots and digits that aren't numbers.
    rest = text
    for token in re.findall(r"https?://\S+|\b[A-Za-z][\w-]*(?:\.[\w-]+)+", text):
        token = token.rstrip(".,;:)")
        if token not in source:
            return f"mentions {token}, which is not in the evidence"
        rest = rest.replace(token, " ")
    for n in re.findall(r"\d[\d,]*(?:\.\d+)?", rest):
        if float(n.replace(",", "").rstrip(".")) not in known:
            return f"uses the number {n}, which is not in the evidence"
    for w in re.findall(r"[a-z]+", rest.lower()):
        if w in WORDS[2:] and float(WORDS.index(w)) not in known:
            return f"uses the number {w}, which is not in the evidence"
    return None


def facts_for(rec: dict) -> dict:
    """The part of the evidence a model may see: no names, only counts."""
    e = {k: v for k, v in rec["evidence"].items() if k != "grants"}
    if gs := rec["evidence"].get("grants"):
        e |= {"unlikely_to_need_it": len(gs)} if rec["kind"] == "revoke" else {}
    return e


def write(rec: dict, client: httpx.Client | None = None) -> dict:
    fallback = {"text": rec["why"], "source": "template", "note": None}
    base, name = os.environ.get("LLM_BASE_URL"), os.environ.get("LLM_MODEL")
    if not base or not name:
        return fallback | {"note": "No language model is set up."}
    facts = facts_for(rec)
    prompt = ("Explain this access-review finding to an IT admin in two or three plain sentences. Use only the facts given. "
              "Do not add numbers, causes or advice that are not in them.\n"
              f"App: {rec['app']['name']} ({rec['app']['does']})\nSummary: {rec['why']}\nFacts: {json.dumps(facts)}")
    key = os.environ.get("LLM_API_KEY")
    try:
        r = (client or httpx.Client(timeout=30)).post(
            base.rstrip("/") + "/chat/completions", headers={"Authorization": f"Bearer {key}"} if key else {},
            json={"model": name, "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"].strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError, AttributeError) as err:
        return fallback | {"note": f"The language model did not answer ({type(err).__name__})."}
    if problem := check(text, facts, rec["why"] + " " + rec["app"]["name"]):
        return fallback | {"note": f"Model text rejected: {problem}."}
    return {"text": text, "source": "model", "note": None}
