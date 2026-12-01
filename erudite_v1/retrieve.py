"""Retrieval: one lane at a time.

The corpus mixes school facts with cross-cutting wells (visa, usapp, essay, aid). A flat
lexical search over all of them returns the wrong well constantly -- "what is the visa fee"
scored school cost-of-attendance rows because the word "fee" is in both. So routing comes
first and search happens inside the routed lane.

Lane rules, in priority order:
  1. An essay request        -> the essay well.
  2. A visa request          -> the visa well.
  3. A named school          -> that school's rows (+ usapp only if the question is about forms).
  4. Application mechanics   -> usapp.
  5. No school named, cost/aid/deadline ask -> no lane. The caller asks which school.

Within a lane, scoring is IDF-weighted token overlap over id + label, with the label worth
double an id token. Ties break on claim_id so the answer is deterministic.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .ledger import Claim, Ledger

_WORD = re.compile(r"[a-z0-9]+|[\u0980-\u09FF]+")
STOP = {
    "of", "to", "in", "is", "do", "it", "me", "my", "we", "on", "or", "at", "be", "an", "the", "and",
    "for", "what", "how", "does", "much", "are", "you", "can", "about", "with", "have", "has", "this",
    "that", "from", "tell", "please", "your", "mine", "into", "get", "was", "will", "any", "its", "our",
    "i", "a", "if", "so", "there", "they", "them", "he", "she", "his", "her", "am", "also", "would",
    "need", "want", "know", "like", "give", "show",
}

# trigger vocabulary. Banglish and Bangla included: a student typing "khoroch" is asking
# about cost and must not be answered from the visa well.
# per-well synonym sets: the words a student uses that do not appear in the claim label
WELL_SYNONYMS: dict[str, dict[str, set[str]]] = {
    "visa": {
        "fees": {"fee", "fees", "cost", "mrv", "sevis", "i901", "pay", "payment", "how much", "koto", "khoroch"},
        "wait": {"wait", "waiting", "interview", "appointment", "dhaka", "slow", "days", "months", "kobe"},
        "i20": {"i20", "funds", "proof", "financial", "bank", "fdr", "show", "liquid", "cash"},
        "refusal": {"refusal", "refuse", "reject", "214b", "denied", "chance", "rate", "percent"},
        "ds": {"ds", "status", "rule", "court", "injunction", "duration", "blocked"},
        "cpt": {"cpt", "work", "internship", "opt"},
        "social_media": {"social", "media", "vetting", "interview", "account"},
    },
    "usapp": {
        "fee": {"fee", "fees", "cost", "waiver", "pay", "how much", "koto"},
        "css": {"css", "profile", "code", "form"},
        "idoc": {"idoc", "document", "upload"},
        "timeline": {"timeline", "when", "deadline", "date", "august", "january", "kobe"},
    },
}

TRIGGERS: dict[str, set[str]] = {
    "cost": {"cost", "costs", "coa", "tuition", "price", "expensive", "khoroch", "kharcha",
             "খরচ", "ব্যয়", "ব্যয়", "টাকা", "budget", "afford", "sticker", "attendance",
             "fees", "fee", "খরচা", "কত"},
    "aid": {"aid", "scholarship", "award", "grant", "britti", "বৃত্তি", "coverage", "debt", "loan",
            "loans", "need", "blind", "aware", "pfaa", "contribut", "contribution", "package",
            "waiver", "waive", "financial", "fund", "সাহায্য", "আর্থিক", "স্কলারশিপ", "ঋণ"},
    "deadline": {"deadline", "deadlines", "kobe", "কবে", "তারিখ", "early", "ea", "ed", "due",
                 "submit", "timeline", "november", "january", "february", "date", "when",
                 "শেষ", "সময়", "সময়সীমা"},
    "admissions": {"admit", "rate", "acceptance", "sat", "act", "test", "tests", "english", "toefl",
                   "ielts", "duolingo", "det", "interview", "essay", "essays", "supplement",
                   "recommendation", "teacher", "counselor", "transcript", "portfolio", "arts",
                   "acceptable", "middle50"},
    "formen": {"css", "idoc", "pfaa", "isffa", "isfaa", "portal", "common", "coalition", "fee",
               "waiver", "code", "form", "forms", "document", "documents", "docs", "translation",
               "certif", "checklist"},
    "visa": {"visa", "f1", "i20", "ds160", "sevis", "mrv", "214b", "refusal", "opt", "cpt",
             "i901", "consulate", "dhaka", "interview", "ভিসা", "ভীসা", "immigration", "f-1",
             "fund", "funds", "sponsor", "bank", "fdr", "loan", "documents", "process",
             "after", "next", "step", "steps", "timeline"},
    "essay": {"essay", "essays", "statement", "রচনা", "draft", "writing", "prompt"},
}
# which trigger beats which when several match
PRIORITY = ("essay", "visa", "formen", "admissions", "deadline", "aid", "cost")

# intent words that decide WHICH row inside a lane, independent of the label wording
INTENT: dict[str, set[str]] = {
    "need_blind": {"blind", "need", "blindneed", "policy", "international"},
    "need_aware": {"aware", "needaware", "policy", "international"},
    "full_need": {"full", "need", "meet", "meets", "demonstrated", "percent", "100"},
    "loan": {"loan", "loans", "debt", "borrow", "free"},
    "css": {"css", "code", "profile", "form"},
    "idoc": {"idoc", "upload", "document"},
    "deadline": {"deadline", "when", "due", "date", "kobe"},
    "cost": {"cost", "coa", "tuition", "attendance", "budget", "khoroch"},
    "aid": {"aid", "award", "grant", "financial", "scholarship", "package", "average", "cover"},
    "fee": {"fee", "fees", "cost", "pay", "mrv", "sevis", "i901"},
    "wait": {"wait", "waiting", "appointment", "interview", "dhaka", "how", "long", "days", "months"},
}


def _stem(w: str) -> str:
    """Tiny, deterministic plural stripper. 'fees' -> 'fee', 'loans' -> 'loan', 'awards' -> 'award'.
    Deliberately not a real stemmer: a real one would need a dependency and would still not
    handle 'need-blind' vs 'need_blind'."""
    if len(w) > 3 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def words(s: str) -> set[str]:
    """Return BOTH the raw token and its stem. Stemming 'sevis' to 'sevi' silently broke the
    visa lane, so a stem is only ever an addition to the raw token, never a replacement."""
    t = s.lower().replace("-", " ").replace("_", " ").replace(".", " ").replace("/", " ")
    t = t.replace("need blind", "need_blind").replace("need aware", "need_aware")
    out: set[str] = set()
    for w in _WORD.findall(t):
        if w in STOP or len(w) < 2:
            continue
        out.add(w)
        st = _stem(w)
        if st != w:
            out.add(st)
    return out


def id_tokens(claim_id: str) -> list[str]:
    return [_stem(x) for x in claim_id.lower().replace("_", ".").split(".") if x]


def topics_of(message: str) -> list[str]:
    q = words(message)
    return [t for t in PRIORITY if q & TRIGGERS[t]]


class Index:
    def __init__(self, ledger: Ledger, today: str):
        self.items = ledger.usable(today)
        self.df: Counter[str] = Counter()
        self.doc: dict[str, set[str]] = {}
        for c in self.items:
            w = words(c.claim) | {c.school} | set(c.claim_id.replace(".", " ").split())
            self.doc[c.claim_id] = w
            for t in w:
                self.df[t] += 1
        self.n = max(1, len(self.items))

    def idf(self, t: str) -> float:
        return math.log((self.n + 1) / (self.df.get(t, 0) + 0.5)) + 1.0

    def pool(self, topics: list[str], schools: list[str]) -> tuple[list[Claim], str]:
        """-> (candidate rows, lane name). Empty lane means 'ask which school'."""
        if schools:
            want = set(schools)
            rows = [c for c in self.items if (c.scopes & want)]
            if "formen" in topics:
                seen = {r.claim_id for r in rows}
                rows += [c for c in self.items if c.school == "usapp" and (c.scopes & want)
                         and c.claim_id not in seen]
            return rows, "school"
        if not topics:
            return [], "none"
        top = topics[0]
        if top == "essay":
            return [c for c in self.items if c.school == "essay"], "essay"
        if top == "visa":
            return [c for c in self.items if c.school == "visa"], "visa"
        if top == "formen":
            return [c for c in self.items if c.school == "usapp"], "usapp"
        if top == "aid" and not schools:
            # general aid policy with no school named is answerable from the aid well
            rows = [c for c in self.items if c.school == "aid"]
            if rows:
                return rows, "aid"
        return [], "needs_school"

    def _id_boost(self, c: Claim, q: set[str]) -> float:
        """The strongest signal available: the student's own word appearing as a segment of
        the claim id. 'visa fee' -> id becomes [visa, fee] -> exact hit on visa.fees.
        This is what makes retrieval explainable: you can read the id and see why it matched."""
        toks = id_tokens(c.claim_id)
        if not toks:
            return 0.0
        qs = {_stem(w) for w in q}
        boost = 0.0
        if toks[-1] in qs:
            boost += 6.0
        boost += 3.0 * len(set(toks[1:]) & qs)
        # contiguous bigram in the id beats scattered tokens
        for i in range(len(toks) - 1):
            if toks[i] in qs and toks[i + 1] in qs:
                boost += 3.0
        return boost

    def _intent_boost(self, c: Claim, q: set[str]) -> float:
        """Match the student's intent against the claim id and label together. 'need-blind'
        must reach princeton.policy.need_blind_intl even though the label says 'need-blind'
        and the id says 'need_blind_intl': normalise both to the same token space."""
        toks = words(c.claim + " " + c.claim_id.replace("_", " ").replace(".", " "))
        total = 0.0
        for name, trig in INTENT.items():
            if not (q & trig):
                continue
            if name.replace("_", " ") and (set(name.split("_")) & toks):
                total += 2.5
        return total

    def _well_boost(self, c: Claim, q: set[str]) -> float:
        """A well-specific synonym map, so 'how much is the visa fee' reaches visa.fees
        instead of scoring every row that contains the word 'fee'."""
        syn = WELL_SYNONYMS.get(c.school)
        if not syn:
            return 0.0
        boost = 0.0
        key = c.claim_id.split(".")[-1]
        for part, trig in syn.items():
            if part in c.claim_id and (q & trig):
                boost += 3.0
        if key in c.claim_id and (q & syn.get(key, set())):
            boost += 2.0
        return boost

    def search(self, message: str, schools: list[str], topics: list[str], limit: int = 6):
        pool, lane = self.pool(topics, schools)
        q = words(message) - {s for s in schools} - {s.lower() for s in schools}
        expanded: set[str] = set()
        for t in topics:
            expanded |= TRIGGERS[t]
        if not pool:
            return [], lane
        scored: list[tuple[float, str, Claim]] = []
        for c in pool:
            blob = self.doc[c.claim_id]
            label = words(c.claim)
            hit = (blob & (q | expanded)) | (label & expanded)
            if not hit:
                continue
            score = sum(self.idf(t) for t in hit)
            score += 1.0 * len(label & q)          # a label match beats an id-token match
            score += 1.5 * len(label & expanded)   # and a topic match in the label beats both
            score += self._id_boost(c, q)
            score += self._intent_boost(c, q)
            score += self._well_boost(c, q)
            # normalise by label length: a 4-word label otherwise loses to any long label
            # that happens to contain one matching token
            coverage = len(hit) / max(3.0, len(blob))
            score *= 0.6 + 0.8 * coverage
            scored.append((-score, c.claim_id, c))
        scored.sort(key=lambda x: (x[0], x[1]))
        return [c for _, _, c in scored[:limit]], lane
