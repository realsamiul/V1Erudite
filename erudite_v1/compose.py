"""Composition: turn retrieved rows into an answer-shaped draft.

Ranking is not an answer. The question is parsed into an intent, the intent maps to a set of
claim-id topics, and only rows in those topics are shown, in reading order. That is what
makes the deterministic floor (the no-API-key product) presentable on its own.

Output contains [C:] handles only. Numbers are substituted by format.render, so this module
never formats a figure.
"""
from __future__ import annotations

import re

from .ledger import Claim

INTENTS = (
    ("cost", re.compile(r"\b(cost|costs|coa|tuition|attendance|price|khoroch|kharcha|খরচ|budget|"
                        r"expensive|sticker)\b", re.I)),
    ("aid", re.compile(r"\b(aid|award|grant|scholarship|scholarships|financial|britti|বৃত্তি|"
                       r"package|coverage|cover)\b", re.I)),
    ("policy", re.compile(r"\b(need[- ]?blind|need[- ]?aware|policy|meet|meets|full\s+need|"
                          r"demonstrated|loan|loans|debt|merit)\b", re.I)),
    ("deadline", re.compile(r"\b(deadline|deadlines|due|when|kobe|কবে|date|early|regular|"
                            r"reply|submit)\b", re.I)),
    ("forms", re.compile(r"\b(css|idoc|pfaa|isfaa|form|forms|document|documents|docs|code|"
                         r"waiver|translation)\b", re.I)),
    ("admissions", re.compile(r"\b(admit|rate|acceptance|sat|act|test|tests|english|toefl|"
                              r"ielts|duolingo|interview|middle50)\b", re.I)),
    ("fee", re.compile(r"\b(fee|fees|mrv|sevis|i901|pay|cost)\b", re.I)),
    ("wait", re.compile(r"\b(wait|waiting|appointment|interview|dhaka|slow)\b", re.I)),
)

# which claim-id topics answer each intent, in display order
TOPIC_FOR_INTENT: dict[str, tuple[str, ...]] = {
    "cost": ("coa", "tuition", "housing", "food", "book", "personal", "transport", "fee"),
    "aid": ("h6", "h2", "aid", "merit", "scholarship"),
    "policy": ("policy", "aid", "merit"),
    "deadline": ("deadline",),
    "forms": ("aid", "docs", "fee"),
    "admissions": ("admit", "sat", "act", "test", "english"),
    "fee": ("fees", "fee"),
    "wait": ("wait",),
}
# a term that must appear in the claim id for the intent to consider a row
TOPIC_ORDER = ("coa", "tuition", "housing", "food", "book", "personal", "transport",
               "policy", "aid", "h6", "h2", "merit", "loan", "debt", "deadline",
               "admit", "sat", "act", "test", "english", "docs", "fees", "fee", "wait")

# rows that must never be volunteered: edge-case notes and mechanics that only confuse
_NOISE = re.compile(
    r"(tax_nonresident|outside_scholarship|one_shot|reapply|four_year_award|"
    r"waiver_check|api\.|xcheck|gap\.|unacceptable|immigrant_pause|b1b2|travel_ban|"
    r"social_media|educationusa|global_refusal|budget_per_intl|implied_gap|"
    r"activities\.|portfolio|escape)")


def _topics(c: Claim) -> set[str]:
    toks = set(re.split(r"[._]", c.claim_id.lower()))
    return toks & set(TOPIC_ORDER)


def intents_of(question: str) -> list[str]:
    return [name for name, rx in INTENTS if rx.search(question)]


def is_noise(c: Claim) -> bool:
    return bool(_NOISE.search(c.claim_id))


def usable_row(c: Claim) -> bool:
    """A row appears in an answer only if it can show a student something actionable."""
    if c.tier in ("exact_match", "range_bound") and c.value_num is None:
        return False
    if c.tier in ("policy", "cite_only") and not (c.value or "").strip():
        return False
    return True


def _rank(c: Claim, wanted: tuple[str, ...]) -> tuple[int, str]:
    topics = _topics(c)
    for i, t in enumerate(wanted):
        if t in topics:
            return (i, c.claim_id)
    return (99, c.claim_id)


def select(question: str, rows: list[Claim], lane: str) -> list[Claim]:
    rows = [c for c in rows if not is_noise(c) and usable_row(c)]
    if not rows:
        return []
    if lane == "visa":
        # A bundled fee row must be shown as the whole sentence, not split into one number.
        # Keep visa.fees first whenever fees are in play so all three amounts appear at once.
        fees = [c for c in rows if c.claim_id == "visa.fees"]
        rest = [c for c in rows if c.claim_id != "visa.fees"]
        if fees:
            return (fees + rest)[:4]
        return rest[:4]
    if lane in ("usapp", "essay", "aid"):
        cap = 4
        out = sorted(rows, key=lambda c: len(c.claim_id.split(".")))
        # prefer the most specific id (visa.fees over visa.221g) when several match
        return rows[:cap]

    intent = intents_of(question)
    wanted: tuple[str, ...] = ()
    for name in intent:
        wanted += TOPIC_FOR_INTENT.get(name, ())
    if not wanted:
        wanted = TOPIC_ORDER

    hits = [c for c in rows if _topics(c) & set(wanted)]
    pool = hits or rows

    # collapse .min/.max when a parent exists; keep one endpoint otherwise
    ids = {c.claim_id for c in pool}
    out: list[Claim] = []
    seen_base: set[str] = set()
    for c in sorted(pool, key=lambda x: x.claim_id):
        base = c.claim_id
        for suf in (".min", ".max"):
            if base.endswith(suf):
                base = base[:-len(suf)]
                break
        if base in ids and base != c.claim_id:
            continue
        if base in seen_base:
            continue
        seen_base.add(base)
        out.append(c)
    # one fact must not appear twice under two ids
    by_label: dict[str, Claim] = {}
    for c in out:
        by_label.setdefault(c.claim.lower().strip(), c)
    out = list(by_label.values())
    out.sort(key=lambda c: _rank(c, wanted))
    cap = 4 if len(intent) > 1 else 5
    return out[:cap]


def lead(question: str, rows: list[Claim], lane: str) -> str:
    if not rows:
        return ""
    school = rows[0].claim_id.split(".")[0]
    name = school.upper() if len(school) <= 3 else school.capitalize()
    intent = set(intents_of(question))
    if lane == "visa":
        if "wait" in intent:
            return "Here is the current published position on interview waits."
        return "Here is what the official sources say about F-1 fees and rules."
    if lane == "usapp":
        return "Here is how that works in the application process."
    if lane == "aid":
        return "Here is how aid works at these schools, from published policy."
    if lane == "essay":
        return "Here is where I can help on the essay."
    if "cost" in intent:
        return f"Here is what {name} publishes for the 2026-27 student budget."
    if "policy" in intent and "aid" in intent:
        return f"Here is {name}'s published aid policy and what it means for cost."
    if "policy" in intent:
        return f"Here is {name}'s published aid policy."
    if "deadline" in intent:
        return f"Here are the {name} dates I hold, and the date I checked each one."
    if "forms" in intent:
        return f"Here is what {name} requires for the aid application."
    if "aid" in intent:
        return f"Here is what {name} publishes about aid for international students."
    return f"Here is what {name} publishes."


def compose(question: str, rows: list[Claim], lane: str) -> str:
    sel = select(question, rows, lane)
    if not sel:
        return ""
    parts = [lead(question, sel, lane)]
    for c in sel:
        if c.tier == "negative":
            parts.append(f"[C:{c.claim_id}] is not published for this school.")
        elif c.tier == "discrepancy":
            parts.append(f"On {c.claim}: [C:{c.claim_id}].")
        elif c.tier in ("exact_match", "range_bound"):
            parts.append(f"{c.claim}: [C:{c.claim_id}].")
        elif c.unit_n == "bool":
            parts.append(f"[C:{c.claim_id}].")
        else:
            parts.append(f"{c.claim}: [C:{c.claim_id}].")
    return " ".join(parts)
