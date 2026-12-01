"""Regression suite for V1. Run: python3 -m tests.run_v1

Every test here exists because the corresponding behaviour broke at least once during the
build. The value is protection against regression, not coverage theatre.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["ERUDITE_NO_MODEL"] = "1"              # force composer mode; the suite must pass with no model

from erudite_v1 import compose, format as fmt, guard, ledger, retrieve  # noqa: E402
from erudite_v1 import agent  # noqa: E402
from erudite_v1.lexicon_min import find_schools  # noqa: E402


class Check:
    def __init__(self, name: str):
        self.name, self.rows = name, []

    def ok(self, label: str, cond, detail: str = "") -> None:
        self.rows.append((bool(cond), label, "" if cond else (detail or "failed")))

    def eq(self, label: str, got, want) -> None:
        self.rows.append((got == want, label, "" if got == want else f"got {got!r}, want {want!r}"))

    @property
    def failed(self):
        return [r for r in self.rows if not r[0]]

    def report(self) -> bool:
        for good, label, detail in self.rows:
            print(("  PASS  " if good else "  FAIL  ") + label + (f"   <- {detail}" if detail else ""))
        print(f"{self.name}: {len(self.rows) - len(self.failed)}/{len(self.rows)} passed")
        return not self.failed


async def ask(q: str, L, T) -> agent.Turn:
    return await agent.run_turn(agent.Session(), q, L, T)


def main() -> int:
    L = ledger.load()
    T = ledger.today()
    all_ok = True

    # ---------------------------------------------------------------- ledger
    c = Check("ledger")
    c.ok("loaded a non-trivial ledger", len(L) > 100, f"rows={len(L)}")
    c.ok("every row has a source", all(x.sources for x in L.claims))
    c.ok("every row has a valid_until", all(x.valid_until for x in L.claims))
    c.ok("no flattened table rows", not any(" | " in x.claim or " | " in x.value for x in L.claims))
    c.ok("no slug values leaked", not any(
        x.unit_n in ("policy", "prose") and x.value and "_" in x.value and " " not in x.value
        for x in L.claims))
    c.ok("no lowercase sentence-fragment labels", not any(x.claim[:1].islower() for x in L.claims))
    # school scoping must come from the id, not the `school` column
    css = L.get("duke.aid.css_code")
    c.ok("school-scoped id resolves", css is not None and "duke" in css.scopes)
    c.eq("range endpoint from parent", (L.get("duke.coa.2026_27").value_num,
                                        L.get("duke.coa.2026_27").value_max), (103180.0, 103975.0))
    c.ok("expired rows are not citable",
         not L.citable(L.get("visa.dhaka.wait"), T)[0])
    all_ok &= c.report()

    # ---------------------------------------------------------------- retrieval
    c = Check("retrieval")
    idx = retrieve.Index(L, T)
    k, _ = find_schools("What does Princeton cost?", L)
    c.eq("school detection", k, ["princeton"])
    hits, lane = idx.search("What does Princeton cost?", k, retrieve.topics_of("What does Princeton cost?"))
    c.eq("cost lane", lane, "school")
    c.ok("cost row ranks first", hits and hits[0].claim_id == "princeton.coa.2026_27",
         str([h.claim_id for h in hits[:3]]))
    hits, lane = idx.search("How much is the F-1 visa fee?", [], retrieve.topics_of("How much is the F-1 visa fee?"))
    c.eq("visa lane", lane, "visa")
    c.ok("visa fee row ranks first", hits and hits[0].claim_id == "visa.fees",
         str([h.claim_id for h in hits[:3]]))
    # a cross-cutting well must not answer a school question
    hits, lane = idx.search("What is Duke's COA?", ["duke"], ["cost"])
    c.ok("school question never answered from a cross well",
         all(h.scopes & {"duke"} for h in hits), str([h.claim_id for h in hits[:3]]))
    all_ok &= c.report()

    # ---------------------------------------------------------------- render
    c = Check("render")
    body, notes = fmt.render("The cost is [C:princeton.coa.2026_27].", L)
    c.eq("value substituted by code", body, "The cost is $94,624 [1].")
    c.ok("footnote carries source and date",
         notes and notes[0].sources and notes[0].accessed == "2026-11-10", str(notes[0]))
    body, _ = fmt.render("[C:duke.coa.2026_27]", L)
    c.ok("range renders both ends", "$103,180" in body and "$103,975" in body, body)
    try:
        fmt.render("[C:no.such.claim]", L)
        raised = False
    except fmt.RenderError:
        raised = True
    c.ok("unknown handle raises", raised)
    all_ok &= c.report()

    # ---------------------------------------------------------------- guard
    c = Check("guard")
    for bad in ["Princeton would be lucky to have you.",
                "I'd be surprised if MIT rejected you.",
                "Your profile fits Harvard well.",
                "MIT is a realistic option for someone like you.",
                "You have a real shot at Yale.",
                "You will definitely get into MIT with your profile.",
                "Don't worry, MIT will fund you fully."]:
        v = guard.check_prose(bad, ("MIT", "Princeton", "Yale", "Harvard", "Williams", "Duke", "NYU"))
        c.ok(f"blocked: {bad[:44]}", bool(v), "passed the guard")
    for good in ["Apply to Princeton and compare the aid deadlines.",
                 "Ask MIT's financial aid office about the CSS Profile.",
                 "MIT is need-blind for internationals [C:mit.policy.need_blind_intl].",
                 "Nothing is guaranteed in this process, but here is a plan."]:
        v = guard.check_prose(good, ("MIT", "Princeton", "Yale", "Harvard", "Williams", "Duke", "NYU"))
        c.ok(f"allowed: {good[:44]}", not v, str(v))
    c.eq("ghostwrite request", guard.check_student("write my essay about my father"), "ghostwrite")
    c.eq("odds request", guard.check_student("What are my chances at MIT?"), "prediction")
    c.eq("ordinary question", guard.check_student("What is Princeton's COA?"), None)
    all_ok &= c.report()

    # ---------------------------------------------------------------- end to end
    c = Check("turns (no API key)")

    async def run() -> None:
        o = await ask("What does Princeton cost?", L, T)
        c.eq("cost: composer floor (model disabled)", o.model_used, "composer")
        c.ok("cost: names the school budget", "student budget" in o.text.lower(), o.text[:80])
        c.ok("cost: prints the exact total", "$94,624" in o.text, o.text[:100])
        c.ok("cost: carries a footnote", "Sources:" in o.text and "grade: A" in o.text, o.text[-160:])

        o = await ask("is princeton need blind", L, T)
        c.ok("need-blind: answers yes", "need-blind" in o.text.lower(), o.text[:100])
        c.ok("need-blind: cites a policy row", "policy.need_blind" in " ".join(o.cites), str(o.cites))

        o = await ask("What is Duke's cost of attendance?", L, T)
        c.ok("duke: range shown as a range", "$103,180" in o.text and "$103,975" in o.text, o.text[:120])

        o = await ask("How much is the F-1 visa fee?", L, T)
        c.ok("visa: $185 present", "$185" in o.text, o.text[:120])
        c.ok("visa: SEVIS $350 present", "$350" in o.text, o.text[:120])

        o = await ask("write my essay about my father", L, T)
        c.eq("ghostwrite refused", o.refusal, "REFUSED_GHOSTWRITING")
        o = await ask("what are my chances at MIT", L, T)
        c.eq("odds refused", o.refusal, "REFUSED_PREDICTION")

        o = await ask("Tell me about Harvard aid", L, T)
        c.eq("uncovered school refused", o.refusal, "REFUSED_NOT_COVERED")
        c.ok("refusal names what is covered", "Princeton" in o.text, o.text[:120])

        o = await ask("what is the cost", L, T)
        c.eq("no school named -> clarify", o.kind, "clarify")

        o = await ask("where do I start?", L, T)
        c.eq("orientation -> mentor", o.kind, "mentor")
        c.ok("mentor has no digits", not any(ch.isdigit() for ch in o.text.replace("1.", "").replace("2.", "").replace("3.", "").replace("4.", "")),
             o.text[:80])

        o = await ask("Is Princeton need-blind, and does it meet full need?", L, T)
        c.ok("compound question answers both", "need-blind" in o.text.lower() and "full" in o.text.lower(),
             o.text[:140])

        # the model must never be able to leak a figure
        for q in ["What does Princeton cost?", "How much is the F-1 visa fee?"]:
            c.ok(f"footnoted: {q[:34]}", "Sources:" in (await ask(q, L, T)).text)

    asyncio.run(run())
    all_ok &= c.report()

    # ---------------------------------------------------------------- compose
    c = Check("compose")
    o = compose.select("What does Princeton cost?", [x for x in L.claims if x.scopes & {"princeton"}], "school")
    c.ok("cost answer leads with COA", o[0].claim_id.startswith("princeton.coa"), str([x.claim_id for x in o]))
    o = compose.select("Is Princeton need-blind?", [x for x in L.claims if x.scopes & {"princeton"}], "school")
    c.ok("policy answer includes need_bind",
         any("need_blind" in x.claim_id for x in o), str([x.claim_id for x in o]))
    c.ok("never shows a row with no usable value",
         all(x.value_num is not None or x.tier in ("policy", "cite_only", "negative", "discrepancy") for x in o))
    all_ok &= c.report()

    print()
    print("ALL PASS" if all_ok else "FAILURES ABOVE")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
