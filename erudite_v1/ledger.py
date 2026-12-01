"""Ledger loading for V1 Erudite.

Two sources, one shape:
  data/ledger.tsv         sanitised runtime ledger (tools/prepare_ledger.py)
  data/PROVENANCE.tsv     the raw research index; used by /api/audit only

The runtime never reads the raw file. A number with no source is dead, and a row that
failed the sanitiser never reaches a student.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
LEDGER = DATA / "ledger.tsv"

CITABLE = {"verified", "derived", "verified_public", "discrepancy"}
NUMERIC = {"usd", "bdt", "pct", "count"}
# wells a student can ask about; the rest are research metadata
WELLS = ("princeton", "mit", "duke", "williams", "nyu", "visa", "usapp", "essay", "aid")


@dataclass(frozen=True)
class Claim:
    claim_id: str
    school: str
    claim: str
    value: str
    unit: str
    status: str
    sources: tuple[str, ...]
    grade: str
    accessed: str
    valid_until: str
    source_quote: str = ""
    value_num: float | None = None
    value_max: float | None = None
    topic: str = ""
    origin: str = ""
    derived_from: tuple[str, ...] = field(default_factory=tuple)
    flag: str = ""

    @property
    def unit_n(self) -> str:
        return (self.unit or "").strip().lower()

    @property
    def scopes(self) -> frozenset[str]:
        """Which school a row speaks for. The claim id is authoritative: the corpus files
        26 school facts under school=usapp with a school-prefixed id (duke.aid.css_code),
        and filtering on `school` alone puts a Duke fact in a Princeton answer."""
        head = self.claim_id.split(".")[0]
        return frozenset({self.school, head})

    @property
    def atomic(self) -> bool:
        """Can this row be shown as one figure?

        A row is atomic when value_num is set and its prose does not contain a SECOND,
        different money or percent figure. "$92,760 before aid (plus travel allowance)" is
        atomic: the number in the prose is value_num itself. "$103,180 to $103,975" is not
        atomic for a single-endpoint row, and the sanitiser splits it upstream.
        """
        if self.value_num is None:
            return False
        if self.value_max is not None:
            return True          # a split range is atomic by construction
        v = (self.value or "").strip()
        if not v:
            return True
        if " | " in v:
            return False
        nums = re.findall(r"[$৳]\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*%", v)
        vals = [a or b for a, b in nums]
        if not vals:
            vals = re.findall(r"\d[\d,]*(?:\.\d+)?", v)
        try:
            return all(abs(float(x.replace(",", "")) - self.value_num) < 1e-9 for x in vals)
        except ValueError:
            return True

    @property
    def tier(self) -> str:
        if self.flag == "discrepancy" or self.status == "discrepancy":
            return "discrepancy"
        if self.flag == "negative" or self.status == "negative_finding":
            return "negative"
        if self.value_num is not None and self.unit_n in NUMERIC and self.atomic:
            return "range_bound" if self.value_max is not None else "exact_match"
        if self.unit_n in ("bool", "policy", "prose"):
            return "policy"
        return "cite_only"

    def expired(self, today: str) -> bool:
        if not self.valid_until:
            return True
        return self.valid_until < today


class Ledger:
    def __init__(self, claims: list[Claim]):
        self.by_id = {c.claim_id: c for c in claims}
        self.claims = claims

    def get(self, cid: str) -> Claim | None:
        return self.by_id.get(cid)

    def __len__(self) -> int:
        return len(self.claims)

    def citable(self, c: Claim, today: str) -> tuple[bool, str]:
        if c.status not in CITABLE and c.status != "negative_finding":
            return False, f"status:{c.status}"
        if not c.sources:
            return False, "no_source"
        if not c.valid_until:
            return False, "no_valid_until"
        if c.expired(today):
            return False, f"expired:{c.valid_until}"
        return True, "ok"

    def usable(self, today: str) -> list[Claim]:
        return [c for c in self.claims if self.citable(c, today)[0]]

    def schools(self) -> list[str]:
        return sorted({c.school for c in self.claims if c.school in WELLS})


def _f(s: str) -> float | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _tup(s: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in re.split(r"[;,]", s or "") if x.strip())


def load(path: Path | None = None) -> Ledger:
    p = path or LEDGER
    if not p.exists():
        raise SystemExit(f"ledger missing: {p}\nRun: python3 tools/prepare_ledger.py")
    out: list[Claim] = []
    with p.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            out.append(Claim(
                claim_id=r["claim_id"], school=r["school"], claim=r["claim"], value=r["value"],
                unit=r["unit"], status=r["status"], sources=_tup(r["source_ids"]),
                grade=r["grade"], accessed=r["accessed"], valid_until=r["valid_until"],
                source_quote=r.get("source_quote", ""), value_num=_f(r["value_num"]),
                value_max=_f(r["value_max"]), topic=r.get("topic", ""), origin=r.get("origin", ""),
                derived_from=_tup(r.get("derived_from", "")), flag=r.get("flag", ""),
            ))
    return Ledger(out)


def today() -> str:
    return date.today().isoformat()
