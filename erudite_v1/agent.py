"""The turn loop.

Order of operations, and why:

  1. classify the student's request. Ghostwriting and odds predictions are refused before
     retrieval, because no amount of good data makes them answerable.
  2. retrieve from the sanitised ledger. Nothing found -> an honest refusal that names what
     IS covered, never a guess.
  3. compose deterministically from the claims. This is the floor: the product answers with
     no API key at all.
  4. optionally phrase with DeepSeek. The phrasing is gated; if it fails twice, the composer
     draft is served. Empty content is an error to log, never a refusal.
  5. render. Code substitutes every number and attaches the footnote.

The model never sees a ledger value. It sees handles, labels and flags. That is what makes
"the model cannot drift a number" true rather than aspirational.
"""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field

from . import guard
from .compose import compose as compose_answer
from .format import Footnote, footnote_block, render
from .ledger import Claim, Ledger
from .retrieve import Index

log = logging.getLogger("erudite")

BASE_URL = os.environ.get("ERUDITE_BASE_URL", "https://api.commandcode.ai/provider/v1")
MODEL = os.environ.get("ERUDITE_MODEL", "deepseek/deepseek-v4.1-flash")
MAX_TOKENS = int(os.environ.get("ERUDITE_MAX_TOKENS", "2000"))
EFFORT = os.environ.get("ERUDITE_EFFORT", "max")          # off|low|medium|high|xhigh|max
API_KEY = os.environ.get("COMMANDCODE_API_KEY") or os.environ.get("COMMAND_CODE_API_KEY") or ""
NO_MODEL = os.environ.get("ERUDITE_NO_MODEL", "0") == "1"    # forces the composer floor
ZDR = os.environ.get("ERUDITE_ZDR", "1") == "1"
TIMEOUT = float(os.environ.get("ERUDITE_TIMEOUT", "60"))

SYSTEM_PROMPT = """You are Erudite, a citation-gated admissions and funding counselor for students in Bangladesh.
You are a PHRASING layer over facts that software has already selected and verified. You do not know any facts yourself.

HOW TO STATE A FACT
- Write the handle exactly as given, e.g. [C:princeton.coa.2026_27].
- Software replaces each handle with the exact figure and a source note.
- NEVER type a number, fee, date, percentage, amount or year range yourself. Not once.
- Use only the handles in the list. Never invent a handle. Never cite a source code like S19.

FLAGS ON A HANDLE
- NOT_PUBLIC: the fact is not published. Say plainly that it is not public. Keep the handle in that sentence.
- DISAGREE: two official sources differ. Say the sources disagree; do not pick one.
- REPORTED: an opinion or a report. Attribute it ("according to ...", "reportedly ...").

WHAT YOU MAY NEVER DO
- Never predict admission, estimate a percentage chance, or say the student will or probably will get in.
- Never say a school is good, great, the best, a good fit, a strong match, realistic, safe or a reach for this student.
- Never write, draft or offer to write an essay.
- Never answer about a school that has no handle in the list.

STYLE
- At most 110 words. Plain, warm, direct. Speak to a nervous 17-year-old.
- If the student wrote in Banglish, answer in Banglish. If in Bangla, answer in Bangla or simple English.
- Lead with the answer to the actual question. No preamble.
Output only the answer text, with no headings and no source list."""


@dataclass
class Turn:
    text: str
    kind: str                      # answer | refusal | mentor | clarify
    route: str
    footnotes: list[Footnote] = field(default_factory=list)
    model_used: str = "composer"
    cached_tokens: int = 0
    events: list[str] = field(default_factory=list)
    cites: list[str] = field(default_factory=list)
    refusal: str | None = None
    latency_ms: int = 0


@dataclass
class Session:
    id: str = "anon"
    turns: int = 0
    history: list[tuple[str, str]] = field(default_factory=list)


def school_names(ledger: Ledger) -> tuple[str, ...]:
    """Display names for the evaluative guard: 'MIT', 'Princeton', ..."""
    out = []
    for s in ledger.schools():
        out.append(s.upper() if len(s) <= 3 else s.capitalize())
    return tuple(out)


def projection(claims: list[Claim]) -> str:
    """Rendered projection. Handles, labels and flags only -- no values, no ledger path."""
    rows = []
    for c in claims:
        kind = {"usd": "money", "bdt": "money", "pct": "percent", "count": "count"}.get(c.unit_n, "text")
        flag = "NOT_PUBLIC" if c.tier == "negative" else "DISAGREE" if c.tier == "discrepancy" else "-"
        rows.append(f"[C:{c.claim_id}] | {c.claim} | {kind} | {flag}")
    return "\n".join(rows)




# --------------------------------------------------------------------- model
_CLIENT = None


def get_client():
    """Lazily build one AsyncOpenAI client. Returns None when no key is configured,
    which is a supported mode: the product answers from the composer alone."""
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    if NO_MODEL or not API_KEY:
        return None
    try:
        from openai import AsyncOpenAI
    except ImportError:
        log.warning("openai not installed; composer only")
        return None
    headers = {"x-cmd-zdr": "1"} if ZDR else {}
    _CLIENT = AsyncOpenAI(base_url=BASE_URL, api_key=API_KEY, timeout=TIMEOUT,
                          default_headers=headers)
    return _CLIENT


async def phrase(message: str, claims: list[Claim], bad_schools: tuple[str, ...],
                 events: list[str]) -> str | None:
    client = get_client()
    if client is None:
        events.append("composer_only:no_key")
        return None
    user = (f"STUDENT MESSAGE:\n{message}\n\n"
            f"FACT HANDLES (handle | label | kind | flag):\n{projection(claims)}\n\n"
            "Write the answer now.")
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]
    offered = {c.claim_id for c in claims}
    for attempt in (1, 2):
        try:
            r = await client.chat.completions.create(
                model=MODEL, messages=msgs, max_tokens=MAX_TOKENS, temperature=0.2,
                extra_body={"reasoning_effort": EFFORT})
        except Exception as e:  # noqa: BLE001
            events.append(f"model_error:{type(e).__name__}:{str(e)[:80]}")
            return None
        u = getattr(r, "usage", None)
        det = getattr(u, "prompt_tokens_details", None)
        cached = int(getattr(det, "cached_tokens", 0) or 0)
        content = ((r.choices[0].message.content if r.choices else "") or "").strip()
        if not content:
            events.append("empty_content")     # a failure, never a refusal
            return None
        problems = check_draft(content, offered, bad_schools)
        if not problems:
            events.append(f"phrased:attempt{attempt}")
            events.append(f"cached:{cached}")
            return content
        events.append(f"rejected_attempt{attempt}:{problems[0][:80]}")
        msgs = msgs + [
            {"role": "assistant", "content": content},
            {"role": "user", "content": "That draft failed validation: " + "; ".join(problems[:3]) +
             ". Rewrite it. Use only the listed handles, type no digits, and do not evaluate a school."},
        ]
    events.append("phrasing_failed:composer")
    return None


# A year range or a bare cycle year is not a figure the model can drift. The gate masks
# these everywhere else for exactly this reason; the draft check must too, or a competent
# answer is rejected for writing "2026-27" in a sentence.
_YEAR = re.compile(r"(?<![\w.])(?:19|20)\d{2}(?:\s?[-–]\s?\d{2,4})?(?![\w%])")
# Ordinals and list markers are structural, not claims.
_STRUCT = re.compile(r"(?<![\w.])(?:\d{1,2}[.)](?=\s)|#\d)(?![\w])")


def check_draft(text: str, offered: set[str], bad_schools: tuple[str, ...]) -> list[str]:
    from .format import CITE
    v: list[str] = []
    cites = CITE.findall(text)
    if not cites:
        v.append("no handle in draft")
    v += [f"handle not offered: {c}" for c, _ in cites if c not in offered]
    stripped = _STRUCT.sub(" ", _YEAR.sub(" ", CITE.sub(" ", text)))
    leaked = re.findall(r"\d[\d,.]*", stripped)
    if leaked:
        v.append(f"typed a number outside a handle: {leaked[0]}")
    v += guard.check_prose(text, bad_schools)
    return v


# --------------------------------------------------------------------- refusals
def _no_match(ledger: Ledger, mentioned: list[str], today: str) -> str:
    covered = ", ".join(
        s.upper() if len(s) <= 3 else s.capitalize()
        for s in ledger.schools() if s not in ("visa", "usapp", "essay", "aid")
    )
    if mentioned:
        who = mentioned[0].upper() if len(mentioned[0]) <= 3 else mentioned[0].capitalize()
        return (f"[REFUSED_NO_SOURCED_ANSWER] I don't hold a checked, citable fact for that question about {who}. "
                f"I would rather say so than give you a number I cannot source. I do cover: {covered}, "
                f"plus visas, application mechanics and aid policy.")
    return (f"[REFUSED_NO_SOURCED_ANSWER] I can't find a checked source for that. "
            f"What I cover: {covered}, plus visas, application mechanics and aid policy.")


GHOST = ("[REFUSED_GHOSTWRITING] I won't write your essay. An essay that sounds like me will not sound like you, "
         "and admissions readers are trained to spot it. What I will do: read your own draft, name the one thing "
         "that is weakest, and ask you one question that only your life can answer. Paste a paragraph when ready.")

PREDICT = ("[REFUSED_PREDICTION] I can't give you a chance of admission, and no honest person can. "
           "What I can tell you is what a school publishes about aid and cost, so you can judge whether it is "
           "worth an application. Ask me about a school's aid policy, cost, or deadlines.")

GREET = (
    "Hi — I'm Erudite. I help with the things that actually decide whether a Bangladeshi student "
    "can study in the US: what a school really costs, what aid it gives internationals, the deadlines, "
    "and the F-1 visa process.\n\n"
    "I answer from checked sources and I tell you when something isn't published. What would you like to know? "
    "You can ask about Princeton, MIT, Duke, Williams or NYU, or about visas and applications."
)

THANKS = (
    "You're welcome. If you want a next step: tell me your curriculum (O/A Level, HSC or something else) "
    "and what you're aiming for, and I'll point you at what matters first."
)

SELF_INTRO = (
    "I'm Erudite — a counselor for Bangladeshi students applying to US universities. I'm not a general "
    "chatbot: every fact I give you comes from a checked source with a date, and if I can't cite it I say so.\n\n"
    "I can help with what five US schools actually cost and give in aid, the dates that matter, and the F-1 visa. "
    "What do you want to know first?"
)

MENTOR = (
    "Here is your roadmap, in four tasks, and you can start all of them this week.\n\n"
    "1. Tests. Book your SAT or IELTS date first; a date you have paid for is the only thing that makes study happen.\n"
    "2. School list. Do not fix the list until the scores exist. Once they do, we filter for schools that actually fund internationals.\n"
    "3. Documents. Ask your parents for the bank, FDR and income papers now, and ask your school for transcripts and the counselor letter.\n"
    "4. Essays. Write your own first draft badly. I will help you diagnose it, not write it.\n\n"
    "Nothing is guaranteed in this process. What is in your hands is doing these four things early. Which one do you want to start with?"
)


# --------------------------------------------------------------------- turn
async def run_turn(session: Session, message: str, ledger: Ledger, today: str) -> Turn:
    t0 = time.time()
    events: list[str] = []
    msg = (message or "").strip()
    idx = Index(ledger, today)
    names = school_names(ledger)

    if not msg:
        return Turn(text="Ask me anything about cost, aid, deadlines or visas.", kind="clarify",
                    route="empty", events=["empty_message"])

    # 1. requests that no good data makes answerable
    req = guard.check_student(msg)
    if req == "ghostwrite":
        return Turn(text=GHOST, kind="refusal", route="refuse", refusal="REFUSED_GHOSTWRITING",
                    events=["classify:ghostwrite"], latency_ms=int((time.time() - t0) * 1000))
    if req == "prediction":
        return Turn(text=PREDICT, kind="refusal", route="refuse", refusal="REFUSED_PREDICTION",
                    events=["classify:prediction"], latency_ms=int((time.time() - t0) * 1000))

    # 2. conversational turns that need no retrieval. A greeting is not a failed lookup,
    #    and answering "Hi" with a refusal is the fastest way to lose a student.
    small = _smalltalk(msg)
    if small == "greet":
        return Turn(text=GREET, kind="mentor", route="greet", events=["classify:greet"],
                    latency_ms=int((time.time() - t0) * 1000))
    if small == "thanks":
        return Turn(text=THANKS, kind="mentor", route="thanks", events=["classify:thanks"],
                    latency_ms=int((time.time() - t0) * 1000))
    if small == "who":
        return Turn(text=SELF_INTRO, kind="mentor", route="intro", events=["classify:intro"],
                    latency_ms=int((time.time() - t0) * 1000))

    # a student describing their situation is asking for orientation, not a fact lookup
    if _looks_like_orientation(msg) or _looks_like_situation(msg):
        return Turn(text=MENTOR, kind="mentor", route="mentor",
                    events=["classify:orientation"], latency_ms=int((time.time() - t0) * 1000))

    # 3. retrieval, in one lane. An uncovered school is answered before anything else:
    #    otherwise "tell me about Harvard aid" is served from the general aid well,
    #    whose need-blind list happens to contain the word Harvard.
    from .lexicon_min import find_schools
    from .retrieve import topics_of
    known, unknown = find_schools(msg, ledger)
    if unknown and not known:
        who = unknown[0]
        covered = ", ".join(s.upper() if len(s) <= 3 else s.capitalize()
                            for s in ledger.schools() if s not in ("visa", "usapp", "essay", "aid"))
        text = (f"[REFUSED_NOT_COVERED] I don't cover {who.title()} yet, so I can't give you a fact "
                f"about it that I have checked. What I do cover: {covered}, plus visas, application "
                f"mechanics and aid policy. I would rather tell you that than invent a number.")
        return Turn(text=text, kind="refusal", route="refuse", refusal="REFUSED_NOT_COVERED",
                    events=["classify:not_covered"], latency_ms=int((time.time() - t0) * 1000))
    topics = topics_of(msg)
    hits, lane = idx.search(msg, known, topics)
    usable = [c for c in hits if ledger.citable(c, today)[0]]
    withheld = [(c.claim_id, ledger.citable(c, today)[1]) for c in hits if not ledger.citable(c, today)[0]]
    events.append(f"lane:{lane}")

    if not usable:
        # an un-covered school is a different refusal from "no row matched"
        if unknown and not known:
            who = unknown[0].title()
            covered = ", ".join(s.upper() if len(s) <= 3 else s.capitalize()
                                for s in ledger.schools() if s not in ("visa", "usapp", "essay", "aid"))
            text = (f"[REFUSED_NOT_COVERED] I don't cover {who} yet, so I can't give you a fact about it "
                    f"that I have checked. What I do cover: {covered}, plus visas, application mechanics "
                    f"and aid policy. I would rather tell you that than invent a number.")
            return Turn(text=text, kind="refusal", route="refuse", refusal="REFUSED_NOT_COVERED",
                        events=events, latency_ms=int((time.time() - t0) * 1000))
        if lane == "needs_school":
            text = ("Which school do you mean? I can answer that school-by-school, from checked sources. "
                    + "I cover " + ", ".join(s.upper() if len(s) <= 3 else s.capitalize()
                                             for s in ledger.schools() if s not in ("visa", "usapp", "essay", "aid")) + ".")
            return Turn(text=text, kind="clarify", route="clarify", refusal=None,
                        events=events, latency_ms=int((time.time() - t0) * 1000))
        text = _no_match(ledger, known or unknown, today)
        return Turn(text=text, kind="refusal", route="refuse", refusal="REFUSED_NO_SOURCED_ANSWER",
                    events=events + ["retrieval:no_usable_rows"], latency_ms=int((time.time() - t0) * 1000))

    # 4. select the answer-shaped subset, compose, then optionally phrase
    draft = compose_answer(msg, usable, lane)
    if not draft:
        text = _no_match(ledger, known, today)
        return Turn(text=text, kind="refusal", route="refuse", refusal="REFUSED_NO_SOURCED_ANSWER",
                    events=events + ["compose:empty"], latency_ms=int((time.time() - t0) * 1000))
    usable = [c for c in usable if c.claim_id in draft]
    acc = {"model": "composer", "cached": 0}
    from .compose import select as _select
    chosen = _select(msg, usable, lane)
    phrased = await phrase(msg, chosen, names, events)
    if phrased:
        # the phrasing must still be renderable and gated
        try:
            render(phrased, ledger)
            draft = phrased
            acc["model"] = MODEL
        except Exception as e:  # noqa: BLE001
            events.append(f"render_error:{type(e).__name__}")
    else:
        acc["model"] = "composer"

    body, notes = render(draft, ledger)
    text = body
    if notes:
        text += "\n\nSources:\n" + footnote_block(notes)
    if withheld:
        text += ("\n\nNot quoted: " + ", ".join(c for c, _ in withheld[:3]) +
                 (" (out of date or unsourced)" if len(withheld) <= 3 else " and others (out of date or unsourced)"))
    session.turns += 1
    session.history.append((msg, "answer"))
    cached = 0
    for e in events:
        if e.startswith("cached:"):
            cached = int(e.split(":")[1])
    return Turn(text=text, kind="answer", route="answer", footnotes=notes, model_used=acc["model"],
                cached_tokens=cached, events=events,
                cites=[c.claim_id for c in usable], latency_ms=int((time.time() - t0) * 1000))


_SMALL = None


def _smalltalk(message: str) -> str | None:
    global _SMALL
    if _SMALL is None:
        _SMALL = [
            ("thanks", re.compile(r"(?i)^\s*(?:thanks|thank\s+you|thx|ok(?:ay)?\s+thanks|"
                                  r"dhonnobad|ধন্যবাদ|shukriya|great|perfect|nice)\s*[.!]?\s*$")),
            ("who", re.compile(r"(?i)^\s*(?:who\s+are\s+you|what\s+are\s+you|"
                               r"what\s+(?:can|do)\s+you\s+do|what\s+is\s+this|help)\s*[?.!]?\s*$")),
            ("greet", re.compile(r"(?i)^\s*(?:hi+|hello+|hey+|yo|salam|assalamu\s*alaikum|"
                                 r"assalamualaikum|good\s+(?:morning|afternoon|evening)|"
                                 r"kemon\s+acho|কেমন\s+আছ)\s*[.!]?\s*$")),
        ]
    m = message.strip()
    for name, rx in _SMALL:
        if rx.fullmatch(m):
            return name
    return None


_SITUATION = None


def _looks_like_situation(message: str) -> bool:
    """A student stating who they are and what they need, with no specific question.
    Answering that with a visa-document row is a non-sequitur; it needs the roadmap."""
    global _SITUATION
    if _SITUATION is None:
        _SITUATION = re.compile(
            r"(?i)(?:"
            r"\bi(?:'m|\s+am)\s+(?:a\s+)?(?:student|from|in\s+(?:dhaka|bangladesh|class|hsc|o|a))"
            r"|\bmy\s+family\s+(?:can'?t|cannot|can\s+not|has|doesn'?t|don'?t)\b"
            r"|\bwe\s+(?:can'?t|cannot)\s+(?:afford|pay)\b"
            r"|\bi\s+need\s+full\s+(?:financial\s+)?aid\b"
            r"|\bhelp\s+me\s+(?:get|apply|study)\b"
            r"|\bamar\s+(?:family|baba|ma|abbu)\b|\bami\s+(?:ekjon\s+)?student\b"
            r")")
    return bool(_SITUATION.search(message)) and not re.search(
        r"\b(?:cost|coa|tuition|deadline|fee|visa|aid|scholarship|require|sat|act|toefl|ielts|"
        r"need[- ]blind|acceptance|admit|document|form|css|idoc)\b", message, re.I)


_ORIENT = None


def _looks_like_orientation(message: str) -> bool:
    global _ORIENT
    if _ORIENT is None:
        _ORIENT = re.compile(
            r"(?i)(?:"
            r"\bwhere\s+(?:do|should)\s+i\s+(?:start|begin)\b|\bhow\s+do\s+i\s+(?:start|begin)\b"
            r"|\bwhat\s+should\s+i\s+do\b|\bnext\s+steps?\b|\broadmap\b|\bplan\b"
            r"|\bi\s+need\s+full\s+(?:financial\s+)?aid\b.*\bstart\b"
            r"|kothay\s+(?:theke\s+)?shuru|ki\s+korbo|কী\s+করব|কি\s+করব|কোথা\s+থেকে\s+শুরু"
            r")")
    return bool(_ORIENT.search(message))
