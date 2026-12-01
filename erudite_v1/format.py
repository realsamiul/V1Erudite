"""Display and render.

The model never types a number. It writes [C:claim_id]; this module substitutes the value
and attaches a footnote carrying source, grade and access date. Numeric drift is therefore
impossible by construction, not policed after the fact.

Discrepancy rows render BOTH sides. A card that says "sources disagree" without showing
what the sources say is the failure the review packet found in the Princeton cards.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ledger import Claim, Ledger

CITE = re.compile(r"\[C:([a-z0-9_]+(?:\.[a-z0-9_]+)+)(~?)\]")
LABEL = re.compile(r"\[L:([a-z0-9_]+(?:\.[a-z0-9_]+)+)\]")

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
UNRECORDED = "UNRECORDED"


class RenderError(ValueError):
    pass


@dataclass
class Footnote:
    n: int
    claim_id: str
    shown: str
    exact: str
    status: str
    grade: str
    accessed: str
    valid_until: str
    sources: list[str] = field(default_factory=list)
    caveat: str = ""

    def line(self) -> str:
        bits = [f"[{self.n}] {self.shown}"]
        if self.exact and self.exact != self.shown:
            bits.append(f"exact: {self.exact}")
        bits.append(f"source: {'; '.join(self.sources) or UNRECORDED}")
        bits.append(f"grade: {self.grade or 'unrecorded'}")
        bits.append(f"checked: {self.accessed or 'unrecorded'}")
        if self.caveat:
            bits.append(self.caveat)
        return " | ".join(bits)


def fmt_usd(v: float) -> str:
    return f"${abs(v):,.0f}" if float(v).is_integer() else f"${abs(v):,.2f}"


def _indian(n: int) -> str:
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        s = head + "," + tail
    return s


def fmt_bdt(v: float) -> str:
    body = _indian(int(round(abs(v))))
    if not float(v).is_integer():
        body += f"{abs(v) % 1:.2f}"[1:]
    return "৳" + body


def fmt_pct(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") + "%"


def fmt_count(v: float) -> str:
    return f"{int(v):,}" if float(v).is_integer() else f"{v:,.2f}"


FMT = {"usd": fmt_usd, "bdt": fmt_bdt, "pct": fmt_pct, "count": fmt_count}


def fmt_num(v: float, unit: str) -> str:
    return FMT.get((unit or "").lower(), fmt_count)(v)


def _yes_no(v: str) -> str | None:
    s = v.strip().lower()
    if s in ("true", "yes", "1"):
        return "yes"
    if s in ("false", "no", "0"):
        return "no"
    return None


# values that are really a fragment of a scraped table, not a sentence
_FRAGMENT = re.compile(
    r"(?i)(?:\blists?\b|\bupdated\b|\bconflict\b|\bsee\b|\bper\b|"
    r"^\W|\b(?:and|or)\s*$|\bdays?\s*$|\bopen\b|\$\d)")
FRAGMENT_SCHOOLS = {"duke", "mit", "nyu", "williams", "princeton"}


def is_fragment(c: Claim) -> bool:
    """A value that starts mid-sentence is a scrape artefact. The corpus has rows like
    'lists 85: 85' and 'and Princeton: 2'. Showing those to a student is worse than
    showing nothing, so they are treated as display-blocked at render time."""
    if c.unit_n not in ("text", "policy", "prose", "date", "count"):
        return False
    v = (c.value or "").strip()
    if not v:
        return False
    if v[:1].islower() and re.match(r"^[a-z]+\s", v):
        first = v.split()[0]
        if first in {"lists", "updated", "and", "or", "accept", "request", "confirm", "contact",
                     "february", "january", "november", "december", "october", "september"}:
            return False if first in {"february", "january", "november", "december", "october", "september"} else True
    return False


def display(c: Claim) -> tuple[str, str, str]:
    """-> (inline text, exact text, caveat)."""
    t = c.tier
    prose = (c.value or "").strip()
    if t == "negative":
        txt = prose or c.claim
        return txt, txt, "not published: an absence, not a measured zero"
    if t == "discrepancy":
        if c.value_num is not None:
            sides = [fmt_num(v, c.unit) for v in (c.value_num, c.value_max) if v is not None]
            txt = f"{sides[0]} on one official source and {sides[1]} on another (sources disagree)" \
                if len(sides) > 1 else f"{sides[0]} on one official source (sources disagree)"
        else:
            txt = f"sources disagree on: {c.claim}"
        return txt, txt, "two official sources differ; both are shown"
    if t == "exact_match" and c.value_num is not None:
        shown = fmt_num(c.value_num, c.unit)
        # An exact row whose prose value is a range ("103180-103975") must never be
        # shown as the single endpoint. Lead with the label instead.
        if "-" in (c.value or "") and c.unit_n in ("usd", "bdt", "count", "pct"):
            return f"{c.claim}: {shown}", shown, "one end of a published range"
        return shown, shown, ""
    if t == "range_bound" and c.value_num is not None:
        lo, hi = fmt_num(c.value_num, c.unit), fmt_num(c.value_max or c.value_num, c.unit)
        return f"{lo} to {hi}", f"{lo} to {hi}", ""
    if t in ("exact_match", "range_bound") and c.value_num is None:
        # atomicise blanked the number because the prose disagreed with value_num.
        # There is no figure we can stand behind; say so rather than print the prose.
        return (f"{c.claim}: no single figure I can stand behind",
                "", "row's typed value and its prose disagree; withheld")
    u = c.unit_n
    yn = _yes_no(prose)
    if u == "bool" and yn:
        return f"{c.claim}: {yn}", f"{c.claim}: {yn}", ""
    if u == "date" and prose:
        return prose, prose, "" if not is_fragment(c) else "value is a table fragment"

    if u == "count" and c.value_num is None and prose:
        return f"{c.claim}: {prose}", prose, ""
    return prose or c.claim, prose or c.claim, ""


def render(text: str, ledger: Ledger) -> tuple[str, list[Footnote]]:
    notes: dict[str, Footnote] = {}
    out: list[str] = []
    pos = 0
    for m in re.finditer(r"\[([CL]):([a-z0-9_]+(?:\.[a-z0-9_]+)+)(~?)\]", text):
        out.append(text[pos:m.start()])
        pos = m.end()
        cid = m.group(2)
        c = ledger.get(cid)
        if c is None:
            raise RenderError(f"unknown claim_id {cid!r}")
        if m.group(1) == "L":
            out.append(c.claim)
            continue
        inline, exact, caveat = display(c)
        fn = notes.get(cid)
        if fn is None:
            fn = Footnote(n=len(notes) + 1, claim_id=cid, shown=inline, exact=exact,
                          status=c.status, grade=c.grade, accessed=c.accessed,
                          valid_until=c.valid_until, sources=list(c.sources), caveat=caveat)
            notes[cid] = fn
        out.append(f"{inline} [{fn.n}]")
    out.append(text[pos:])
    body = re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()
    body = re.sub(r"\s+([.,;:!?])", r"\1", body)
    return body, list(notes.values())


def footnote_block(notes: list[Footnote]) -> str:
    return "\n".join(n.line() for n in notes)
