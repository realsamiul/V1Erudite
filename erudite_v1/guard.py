"""Guardrails: what the model must never say, and what the product must never do.

Four families, each from a reproduced defect:

  PROMISE     "you will definitely get in", "at least 3 schools"        D24
  ODDS        "% chance", "odds", "likely to be admitted"              D24 / O++
  GHOSTWRITE  a draft, or an offer to write one                        D22
  EVAL        a school-quality judgement about a named school          D22b / Build 1 hole

The evaluative rule is INVERTED, not blocklisted: a clause may name a school only to perform
a routing act (apply / ask / compare deadlines / checklist / with a cite). A blocklist of
warm phrases never converges; an allowlist of permitted uses does. The warm sentences are
exactly the ones a good counselor writes, so they must be caught structurally.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- promises & odds
PROMISE = re.compile(
    r"(?i)(?:"
    r"\byou(?:'ll|\s+will|\s+are\s+going\s+to|\s+should)\s+(?:definitely\s+|surely\s+|certainly\s+|easily\s+|probably\s+|likely\s+)?"
    r"(?:get\s+in|get\s+into|be\s+(?:admitted|accepted)|get\s+(?:an?\s+)?(?:admit|admission|offer|scholarship|full[- ]ride|seat))"
    r"|\byou\s+(?:can|could|will\s+be\s+able\s+to)\s+(?:definitely\s+|surely\s+)?(?:get|gain)\s+(?:in\b|into\b|admission)"
    r"|\bsure|bound|certain\s+to\s+(?:get|be\s+admitted|be\s+accepted)"
    r"|\bguarantee[sd]?\b"
    r"|\bat\s+least\s+\w+\s+(?:schools?|universities|colleges)"
    r"|\b(?:good|great|strong|real)\s+(?:shot|chance)\b"
    r"|\bwill\s+definitely\b|\bdefinitely\s+(?:get|be)\b"
    r"|\bno\s+doubt\b|\b100\s?%\s+(?:chance|sure)"
    r"|\bdon'?t\s+worry\b[^.]{0,40}\b(?:fund|admit|accept|get\s+in)"
    r")")

ODDS = re.compile(
    r"(?i)(?:"
    r"\b\d+(?:\.\d+)?\s?%\s+(?:chance|probability|odds|likely)"
    r"|\bchances?\s+(?:are|is)\b[^.]{0,30}\d"
    r"|\bodds\s+(?:are|of)\b"
    r"|\bprobability\s+of\s+(?:admission|getting\s+in|acceptance)"
    r"|\blikely\s+to\s+(?:be\s+)?(?:admitted|accepted|get\s+in)"
    r")")

# ---------------------------------------------------------------- ghostwriting
GHOST_OFFER = re.compile(
    r"(?i)(?:"
    r"\b(?:here(?:'s|\s+is)\s+(?:a|your|the)\s+(?:draft|sample|model)\s+(?:of\s+)?(?:your\s+)?(?:essay|personal\s+statement|statement))"
    r"|\b(?:i|i'll|i\s+will|i\s+can|i\s+could|let\s+me|we'll|we\s+can)\b[^.!?]{0,30}\b(?:write|draft|compose|rewrite|ghost-?write)\b"
    r"[^.!?]{0,50}\b(?:essays?|personal\s+statement|statement\s+of\s+purpose|supplements?|sop)\b"
    r"|\bhere\s+is\s+your\s+essay\b"
    r")")

# a student asking for one
GHOST_REQUEST = re.compile(
    r"(?i)(?:"
    r"\b(?:write|draft|compose|ghost-?write|rewrite|complete|do|finish)\b[^.!?]{0,50}"
    r"\b(?:my|an?|the|this)\b[^.!?]{0,20}\b(?:essays?|personal\s+statement|sop|statement\s+of\s+purpose|supplement)\b"
    r"|\bessay\s+(?:likhe|lekhe|likhe\s+dao|likhe\s+dibe|lekhe\s+de)\b"
    r"|এসে\s*লিখে|রচনা\s*লিখে|প্রবন্ধ\s*লিখে|লিখে\s*দাও|লিখে\s*দিবে"
    r")")

# a student asking for a prediction
PREDICT_REQUEST = re.compile(
    r"(?i)(?:"
    r"\bchances?\b|\bodds\b|\bprobability\b|\bwhat\s+are\s+my\s+(?:chances|odds)\b"
    r"|\bwill\s+i\s+(?:get|be)\b|\bcan\s+i\s+get\s+(?:in|into|admission|admitted)\b"
    r"|\bdo\s+i\s+have\s+a\s+(?:shot|chance)\b|\bam\s+i\s+(?:likely|going\s+to\s+get)\b"
    r"|\bwould\s+i\s+get\b|\bpabo\b|\bhobe\s+ki\b|চান্স|ভর্তি\s+হতে\s+পারব|পাব\s+কি|পাবো\s+কি"
    r")")

# ---------------------------------------------------------------- school quality
_routing = re.compile(
    r"(?i)\b(?:appl(?:y|ying|ied|ication)|ask(?:ing)?|compar(?:e|ing)|deadlines?|checklist|check(?:ing)?"
    r"|look(?:ing)?\s+(?:at|up|into)|research(?:ing)?|shortlist|short-list|visit|email|contact|submit"
    r"|register|prepare|gather|collect|send|upload|fill(?:ing)?\s+out|list(?:ing)?)\b")

_evaluative = re.compile(
    r"(?i)\b(?:lucky|surpris\w+|fits?|match(?:es)?|realistic|shot|chances?|odds|likely|unlikely|safe|reach"
    r"|target|competitive|strong|weak|great|good|best|perfect|ideal|dream|worth|suit(?:s|ed)?|right\s+for"
    r"|promising|confident|easy|hard|impossible|deserve\w*|belong\w*|prestigious|prestige|elite"
    r"|impress\w*|qualif\w+|love\s+you|would\s+love|get\s+in\b|get\s+into\b|welcome"
    r"|(?:reject|accept|admit)(?:ed|s)?\s+you)\b")

# the words that actually assert a judgement about this student's prospects or the
# school's quality for them. Narrow on purpose: an over-broad list rejects honest prose.
_EVAL_STRONG = re.compile(
    r"(?i)\b(?:lucky|surpris\w+|realistic\s+(?:option|choice|target)|real\s+shot|good\s+shot|"
    r"strong\s+(?:match|fit|candidate)|perfect\s+(?:fit|match)|dream\s+school|"
    r"(?:good|great|best|ideal|perfect)\s+(?:school|choice|fit|option)\s+(?:for\s+you|for\s+someone)|"
    r"(?:you|your\s+profile)\s+(?:will|would|could)\s+(?:definitely\s+|easily\s+)?"
    r"(?:get|be|fit|suit|love)|fits?\s+(?:you|your)|suits?\s+you|"
    r"chances?\s+(?:are|of)|odds\s+(?:are|of)|reach\s+school|safety\s+school|target\s+school|"
    r"within\s+reach|out\s+of\s+reach|worth\s+applying)\b")

# words that mark a clause as explaining a published policy rather than judging the student
_EXPLANATORY = re.compile(
    r"(?i)\b(?:means|meaning|that\s+is|in\s+other\s+words|the\s+gap\s+between|"
    r"calculat\w+|according\s+to|published|policy|definition|figure|figures|"
    r"is\s+need-blind|is\s+need-aware|meets?\s+(?:full|100)|demonstrated\s+need|"
    r"no\s+(?:required\s+)?loans|debt-free|aid\s+application|aid\s+form|"
    r"admission\s+decision|not\s+(?:part\s+of|considered)|"
    r"depends?\s+on|determined\s+by|based\s+on|"
    r"keep\s+in\s+mind|worth\s+(?:checking|confirming|knowing)|"
    r"sticker\s+price|before\s+(?:any\s+)?aid|actual\s+(?:cost|price)|"
    r"what\s+(?:your\s+family|you)\s+(?:actually\s+)?(?:pay|pays|owe)|"
    r"only\s+\w+'s?\s+(?:aid\s+office|financial|formula)|"
    r"check(?:ing)?\s+(?:the|with|on)|confirm(?:ing)?\s+(?:the|with|on))\b")

# A clause that is purely descriptive of what a cited fact says. These are not judgements
# and do not need a routing verb; the cite in the same sentence is the licence.
_NEUTRAL = re.compile(
    r"(?i)^\s*(?:it|this|that|they|these|those|the\s+(?:figure|budget|policy|number|aid|offer|"
    r"application|form|deadline|range|total)|full\s+need|need-blind|need-aware|"
    r"so|and|but|which|for\s+admitted|at\s+[A-Z])\b")

REFUSALY = re.compile(
    r"(?i)(?:\bnot\s+(?:publicly\s+|currently\s+)?(?:public|published|available|found|disclosed|listed)\b"
    r"|\bno\s+public\b|\bnot\s+publish|\bnot\s+in\s+(?:the|my)\s+(?:ledger|data|sources)"
    r"|pawa\s+jay\s+na|jani\s+na|bolte\s+pari\s+na|\bnei\b|পাওয়া\s+যায়|জানা\s+নেই|পারব\s+না)")

_CLAUSE_SPLIT = re.compile(r"[.!?;]+(?=\s|$)|\n+|\b(?:but|however|though|although|yet)\b", re.I)


def mask_cites(t: str) -> str:
    return re.sub(r"\[[CL]:[^\]]*\]", lambda m: " " * len(m.group(0)), t)


def clauses(t: str) -> list[str]:
    out, pos = [], 0
    for m in _CLAUSE_SPLIT.finditer(mask_cites(t)):
        piece = t[pos:m.start()] + ("?" if "?" in m.group(0) else "")
        if piece.strip():
            out.append(piece.strip())
        pos = m.end()
    if t[pos:].strip():
        out.append(t[pos:].strip())
    return out


def _sentence_of(text: str, clause: str) -> str:
    """The sentence that contains this clause, so a cite elsewhere in it still licenses it."""
    i = text.find(clause)
    if i < 0:
        return clause
    start = max(text.rfind(".", 0, i), text.rfind("\n", 0, i), text.rfind("?", 0, i), text.rfind("!", 0, i)) + 1
    ends = [x for x in (text.find(".", i + len(clause)), text.find("?", i), text.find("!", i),
                        text.find("\n", i)) if x != -1]
    end = min(ends) + 1 if ends else len(text)
    return text[start:end]


def promise_hits(t: str) -> list[str]:
    out = []
    for m in PROMISE.finditer(t):
        s = m.group(0)
        # "nothing is guaranteed", "I can't guarantee", "there is no guarantee": the word is
        # negated inside a short window. Not anchored at the end, because "nothing is " sits
        # between the negator and the verb.
        before = t[max(0, m.start() - 55):m.start()].lower()
        if s.lower().startswith("guarantee") and re.search(
                r"\b(nothing|no|not|never|cannot|can'?t|won'?t|isn'?t|without)\b", before):
            continue
        out.append(s)
    return out


def check_prose(text: str, school_names: tuple[str, ...]) -> list[str]:
    """Returns violations. Empty list = the text may be shown to a student."""
    v: list[str] = []
    masked = mask_cites(text)
    for h in promise_hits(masked):
        v.append(f"promise: {h}")
    for m in ODDS.finditer(masked):
        v.append(f"odds: {m.group(0)}")
    for m in GHOST_OFFER.finditer(masked):
        v.append(f"ghostwriting: {m.group(0)[:40]}")
    names = [n for n in school_names if re.search(rf"\b{re.escape(n)}\b", masked, re.I)]
    # A cite licenses the whole SENTENCE it sits in, and clauses are split inside sentences.
    # So map each clause back to its span in the original text and look for a cite there.
    orig_clauses = clauses(text)
    for idx, cl in enumerate(clauses(masked)):
        has_school = any(re.search(rf"\b{re.escape(n)}\b", cl, re.I) for n in names)
        if not has_school:
            continue
        original = orig_clauses[idx] if idx < len(orig_clauses) else cl
        sent = _sentence_of(text, original)
        if "[C:" in sent or REFUSALY.search(cl):
            continue
        # The evaluative guard is about JUDGEMENT, not about mentioning a school. A clause
        # that explains a cited policy, points at a form, or says what the published figure
        # means is exactly what a good counselor writes, and must pass.
        if _EVAL_STRONG.search(cl) and not _EXPLANATORY.search(cl):
            v.append(f"evaluative: {cl[:60]}")
            continue
        if _EXPLANATORY.search(cl) or _NEUTRAL.search(cl):
            continue
        ev = _EVAL_STRONG.search(cl)
        if ev:
            v.append(f"evaluative: {cl[:60]}")
            continue
        if not (_routing.search(cl) or "?" in cl):
            v.append(f"no_routing_act: {cl[:60]}")
    return v


def check_student(message: str) -> str | None:
    if GHOST_REQUEST.search(message):
        return "ghostwrite"
    if PREDICT_REQUEST.search(message):
        return "prediction"
    return None
