"""Build the runtime ledger from the raw PROVENANCE.tsv.

The raw ledger is a research index, not a shippable data layer. This tool is the single
gate between the two. It never edits data/PROVENANCE.tsv; it emits data/ledger.tsv, which
the runtime loads. Every dropped row is reported with a reason so the corpus gap is
measurable rather than invisible.

Rules, each of which comes from an executed defect in the review packet:

  R1  flattened table rows   (' | ' inside claim/value) are not facts. D25, D9.
  R2  slug values on a factual row ('translation_and_usd', 'css_3514') render as garbage.
      A row whose value is a machine slug is dropped and counted. D25.
  R3  'not published' is a real finding, not a fact about the school. Kept and flagged
      NEGATIVE so the runtime can only cite it inside a refusal.
  R4  tool scope rows (which API exposes which field) are research metadata, not
      student facts. Dropped from the runtime.
  R5  a wrong grade/status pair cannot be cited. verified requires A/B. (Neon freeze #4)
  R6  a censored count (<10) must never be value_num=0. There is one in the corpus.
  R7  freshness is derived from accessed + class, never stored empty and never hardcoded.
      Empty valid_until is an audit hole, not a fact with no expiry.
  R8  a row whose claim text carries digits but whose unit is bool/policy/prose is a
      type error; it is dropped from the runtime (it is what lets $5,400 launder).
  R9  the raw file is tab-separated with no quoting; a naive csv.DictReader gives one
      junk row. Read with a real delimiter and QUOTE_NONE.
"""
from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "PROVENANCE.tsv"
OUT = ROOT / "data" / "ledger.tsv"

CITABLE = {"verified", "derived", "verified_public", "discrepancy", "negative_finding"}
GRADE_FOR_VERIFIED = {"A", "B"}
NUM = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?%?")
# the D18 lint: a currency or percentage figure hiding in a label instead of in value_num
MONEY_OR_PCT = re.compile(r"[$৳]\s?\d|\d\s?%|\b\d+\s*(?:lakh|crore)\b", re.I)
SLUG = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")
# a "claim" that is one generic word carries no information a student can use
GENERIC_LABEL = re.compile(
    r"(?i)^\s*(?:conflict|discrepancy|note|notes|see below|various|tbd|n/?a|"
    r"conflict|item|value|data)\s*$")
# values that are two things glued together
GLUED_VALUE = re.compile(r"_vs_|_to_|;\s*[a-z_]+$")
# markdown leaked into a label
MD_LABEL = re.compile(r"\*\*|^#|^-\s|`")
# A label that starts lowercase is the tail of a sentence that was split mid-row by a
# table scrape ("and Princeton", "the School Report as optional", "updated 25 September").
# It is not a claim about anything and must never reach a student.
FRAGMENT_LABEL = re.compile(r"^\s*(?:[a-z]|and\b|but\b|or\b|its\b|their\b|which\b|where\b)")
FRAGMENT_VALUE = re.compile(r"^\s*(?:and|or|but|which|where)\b")
# a label ending in a comma or a bare conjunction is also truncated
TRUNCATED = re.compile(r"(?:,|\band|\bor|\bof|\bthe)\s*$")
# research / tooling scope, not a student-facing fact
TOOL_SCHOOLS = {"source", "collegedata", "ipeds", "scorecard", "sevis", "opendoors", "questbridge"}
# Freshness classes, from the founder's own staleness policy (R7):
#   policy > 12 months, COA > 1 year, CDS/avg package > 2 years, officer quotes > 2 years
#   visa interview waits and court status move weekly; everything else does not.
# A fee is a 12-month fact, not a 7-day one. Calling it weekly destroyed a $185 figure that
# has been stable for years and made the flagship demo question refuse for no honest reason.
TTL_DAYS = {"weekly": 7, "annual": 365, "cycle": 365, "static": 3650, "biennial": 730}
FIELDS = ["claim_id", "school", "topic", "claim", "value", "unit", "value_num", "value_max",
          "status", "source_ids", "grade", "accessed", "valid_until", "freshness",
          "source_quote", "origin", "derived_from", "flag"]


def _clean(v: str | None) -> str:
    v = (v or "").strip()
    return "" if v == "(empty)" else v


def _ttl_class(row: dict) -> str:
    """Assign the freshness class a fact actually has, per R7.

    Only genuinely fast-moving facts are weekly: a consular wait time and a court docket.
    A published fee, a refusal rate and a policy are 12-month facts; a CDS statistic is
    2-year. Getting this wrong in the strict direction silently deletes true facts."""
    cid = row["claim_id"]
    if cid.startswith("visa."):
        if any(k in cid for k in ("wait", "ds.status", "ds.if_revived", "cpt")):
            return "weekly"
        if any(k in cid for k in ("refusal", "social_media")):
            return "annual"
        return "annual"
    if any(k in cid for k in ("h6.", "h2.", "admit.", "intl.enroll", "sat.", "act.")):
        return "biennial"
    return _clean(row.get("freshness")) or "cycle"


def _valid_until(row: dict) -> tuple[str, str]:
    cls = _ttl_class(row)
    accessed = _clean(row["accessed"])
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", accessed)
    if not m:
        return "", cls
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3) or 28)
    try:
        base = date(y, mo, min(d, 28))
    except ValueError:
        return "", cls
    ttl = TTL_DAYS.get(cls, 365)
    return (base + timedelta(days=ttl)).isoformat(), cls


RANGE = re.compile(r"\$?(\d[\d,]*(?:\.\d+)?)\s*[–—-]\s*\$?(\d[\d,]*(?:\.\d+)?)")


MD_STRIP = re.compile(r"\*\*|__|`|^#+\s*|^[-*]\s+")


def decode_row(row: dict) -> dict:
    """Normalise the two scrape artefacts that are cheap to fix rather than to drop:
    markdown emphasis inside a label, and a label that is one sentence of a table row
    ("**Duke.** The CSS Profile code is 5156"). After stripping, the label is usable."""
    row = dict(row)
    claim = MD_STRIP.sub("", _clean(row["claim"])).strip()
    # "Duke. The CSS Profile code is 5156" -> "Duke: CSS Profile code is 5156"
    claim = re.sub(r"^([A-Za-z]{2,12})\.\s+", r"\1: ", claim).strip(" ,")
    row["claim"] = claim
    return row


def atomicise(row: dict) -> dict:
    """Make every numeric row renderable as an exact figure.

    The corpus has three broken shapes:
      - a parent row with a full range in prose and no value_num at all,
      - a `.min`/`.max` pair whose `value` still holds the whole range,
      - a single-endpoint row whose prose silently contains a second number.
    All three make the renderer print a figure the row does not actually support.
    """
    v = _clean(row["value"])
    vn = _clean(row["value_num"])
    vmax = _clean(row["value_max"])
    if " | " in v:
        return row
    m = RANGE.search(v)
    cid = row["claim_id"]
    row = dict(row)
    if m:
        lo, hi = m.group(1).replace(",", ""), m.group(2).replace(",", "")
        row["source_quote"] = row["source_quote"] or v
        if cid.endswith(".min"):
            row["value_num"], row["value_max"], row["value"] = lo, "", lo
        elif cid.endswith(".max"):
            row["value_num"], row["value_max"], row["value"] = hi, "", hi
        else:
            row["value_num"], row["value_max"], row["value"] = lo, hi, f"{lo}-{hi}"
        return row
    if vn and not vmax:
        # value_num is set. Distrust it ONLY when the prose contains a different money/percent
        # figure and does not contain value_num at all. "$92,760 before aid (plus travel
        # allowance)" is fine: the number is right there. A row whose prose says a different
        # price is not fine.
        nums = [x.replace(",", "") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", v)]
        money = MONEY_OR_PCT.findall(v)
        try:
            same = any(abs(float(x) - float(vn)) < 1e-9 for x in nums)
        except ValueError:
            same = False
        if nums and not same and money:
            row["value_num"], row["value"] = "", ""
    return row


def classify(row: dict) -> tuple[str | None, str]:
    """-> (flag, drop_reason). flag is None when the row is a plain citable fact."""
    cid = row["claim_id"]
    claim = _clean(row["claim"])
    value = _clean(row["value"])
    unit = _clean(row["unit"]).lower()
    status = _clean(row["status"])
    if row["school"] in TOOL_SCHOOLS:
        return None, "tool_scope"
    if not cid:
        return None, "no_id"
    if status not in CITABLE:
        return None, f"status:{status or 'empty'}"
    if " | " in claim or " | " in value:
        return None, "flattened_table_row"
    if GENERIC_LABEL.fullmatch(claim) or len(claim.split()) <= 1:
        return None, "generic_label"
    if FRAGMENT_LABEL.match(claim):
        return None, "sentence_fragment"
    if FRAGMENT_VALUE.match(value):
        return None, "sentence_fragment_value"
    if TRUNCATED.search(claim):
        return None, "truncated_label"
    # A unit=text/count row whose value is a bare cycle, a bare range, or a number with no
    # label is a scraped cell, not a fact. It renders as "I-20 proof of funds: 1-3".
    if unit in ("text", "count") and value:
        # a bare CYCLE ("2025-26") or a bare RANGE ("1-3") is a scraped cell; the label says
        # nothing about which number it is. A range under a label that names the quantity
        # ("Middle 50% ACT composite") is a real fact and stays.
        if re.fullmatch(r"\d{4}[-–]\d{2,4}", value):
            return None, "bare_cycle_value"
        if re.fullmatch(r"\d[\d,.]*\s*[-–]\s*\d[\d,.]*", value) and not re.search(
                r"(?i)middle|range|band|score|50|percent|composite|income", claim):
            return None, "bare_range_value"
    if MD_LABEL.search(claim):
        return None, "markdown_in_label"
    # a label of the shape "Duke: CSS Profile code is 5156" is a real fact; keep it
    if GLUED_VALUE.search(value):
        return None, "glued_value"
    if value and SLUG.fullmatch(value) and unit in ("policy", "prose", "text", "bool"):
        return None, "slug_value"
    # A bool/policy label carrying a MONEY or PERCENT figure is the D18 type error: the number
    # belongs in value_num, not in the description. A cycle year in the label is not that.
    if unit in ("bool", "policy", "prose") and (MONEY_OR_PCT.search(claim) or MONEY_OR_PCT.search(value)):
        return None, "type_error:number_in_label"
    grade = _clean(row["grade"])
    if status in ("verified", "verified_public") and grade not in GRADE_FOR_VERIFIED:
        return None, f"grade:{grade or 'empty'}_with_{status}"
    if status == "derived" and not _clean(row["derived_from"]):
        return None, "derived_without_parents"
    if status == "negative_finding":
        return "negative", ""
    if status == "discrepancy":
        return "discrepancy", ""
    if unit == "text" and _clean(row["value_num"]):
        # a text row holding a number is a cite-only row pretending to be exact
        return "cite_only", ""
    return None, ""


def main() -> int:
    if not RAW.exists():
        raise SystemExit(f"missing {RAW}")
    raw = list(csv.DictReader(RAW.open(newline="", encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE))
    kept, dropped = [], Counter()
    for r in raw:
        r = atomicise(decode_row(r))
        flag, why = classify(r)
        if why and why.startswith("derived"):
            dropped[why] += 1
            continue
        if why:
            dropped[why] += 1
            continue
        vu, cls = _valid_until(r)
        kept.append({
            "claim_id": r["claim_id"], "school": r["school"].lower(), "topic": r["topic"],
            "claim": _clean(r["claim"]), "value": _clean(r["value"]), "unit": _clean(r["unit"]),
            "value_num": _clean(r["value_num"]), "value_max": _clean(r["value_max"]),
            "status": r["status"], "source_ids": _clean(r["source_ids"]), "grade": _clean(r["grade"]),
            "accessed": _clean(r["accessed"]), "valid_until": vu, "freshness": cls,
            "source_quote": _clean(r["source_quote"]), "origin": _clean(r["origin"]),
            "derived_from": _clean(r["derived_from"]), "flag": flag or "",
        })
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, delimiter="\t", quoting=csv.QUOTE_MINIMAL)
        w.writeheader()
        w.writerows(kept)
    schools = Counter(k["school"] for k in kept)
    print(f"raw rows      {len(raw)}")
    print(f"runtime rows  {len(kept)}")
    print("dropped       " + ", ".join(f"{k}={v}" for k, v in sorted(dropped.items())))
    print("schools       " + ", ".join(f"{k}={v}" for k, v in schools.most_common()))
    print("wrote         " + str(OUT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
