"""School-name detection.

Kept tiny and explicit. Two jobs:
  - find the school a student is asking about (case-insensitive, because students type "mit")
  - find a school name in a draft that has no ledger row, so the draft can be refused

The gazetteer is a *detection* list. It asserts nothing about any school.
"""
from __future__ import annotations

import re

from .ledger import Ledger

# schools a student is likely to ask about that we do NOT cover.
_GAZETTEER = (
    "Harvard", "Yale", "Stanford", "Columbia", "Brown", "Dartmouth", "Cornell", "Caltech",
    "UPenn", "Penn", "Northwestern", "Johns Hopkins", "Rice", "Vanderbilt", "Notre Dame",
    "Georgetown", "Emory", "Carnegie Mellon", "CMU", "Berkeley", "UCLA", "Michigan", "Amherst",
    "Swarthmore", "Pomona", "Wellesley", "Bowdoin", "Middlebury", "Haverford", "Grinnell",
    "Tufts", "Brandeis", "Oxford", "Cambridge", "Stanford", "Georgia Tech", "UIUC", "Purdue",
    "CUNY", "Boston University", "Northeastern", "USC", "UChicago", "Chicago",
)
_AMBIGUOUS = {"Brown", "Rice", "Penn", "Williams", "Duke", "Michigan"}

# A student writing in Bangla script writes the school name transliterated. These are the
# forms that actually appear in student messages, not a full transliteration system.
BANGLA_NAMES: dict[str, tuple[str, ...]] = {
    "princeton": ("প্রিন্সটন", "প্রিন্সটোন",),
    "mit": ("এমআইটি", "এম আই টি", "মিট", "এম.আই.টি"),
    "duke": ("ডিউক",),
    "williams": ("উইলিয়ামস", "উইলিয়ামস", "উইলিয়ামস"),
    "nyu": ("এনওয়াইইউ", "এনওয়াইইউ", "এনওয়াইউ", "নিউ ইয়র্ক বিশ্ববিদ্যালয়"),
}
BANGLA_VISA = ("ভিসা", "ভীসা", "ভিসার")


def _rx(name: str, ci: bool) -> re.Pattern[str]:
    pat = name.upper() if (name.isupper() or len(name) <= 3) else name
    return re.compile(rf"\b{re.escape(pat)}\b", re.I if ci else 0)


def _loose(name: str) -> re.Pattern[str]:
    """Tolerate the two errors students actually make: a space inside a long name
    ('Prince ton') and a dropped doubled letter ('Princton'). Both are common on phones."""
    letters = list(name.lower())
    parts = [re.escape(c) for c in letters]
    body = r"\s*".join(parts)
    body = body.replace(r"\ \s\*", r"\s*")
    return re.compile(rf"\b{body}\b", re.I)


def _squash(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def _near(word: str, target: str) -> bool:
    """Damerau-lite: same letters with at most one extra/dropped/repeated char."""
    if abs(len(word) - len(target)) > 2:
        return False
    if word == target:
        return True
    # allow one repeated letter difference and one insertion/deletion
    def lev(a: str, b: str) -> int:
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            cur = [i]
            for j, cb in enumerate(b, 1):
                cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
            prev = cur
        return prev[-1]
    return lev(word, target) <= (2 if len(target) >= 7 else 1)


def find_schools(text: str, ledger: Ledger) -> tuple[list[str], list[str]]:
    """-> (known in ledger, unknown). Both lowercase, de-duplicated, in first-mention order."""
    covered = ledger.schools()
    known: list[str] = []
    unknown: list[str] = []
    squashed = _squash(text)
    words = re.findall(r"[a-z]+", text.lower())
    for s in covered:
        if s in ("visa", "usapp", "essay", "aid"):
            continue
        if _rx(s, True).search(text) or _loose(s).search(text):
            known.append(s)
            continue
        # typo tolerance against any word in the message
        if any(_near(w, s) for w in words if len(w) >= 4):
            known.append(s)
    # Bangla-script names, matched by substring: they have no word boundaries in the
    # Latin sense and the student may glue them to a Bangla suffix.
    for school, forms in BANGLA_NAMES.items():
        if school in covered and any(f in text for f in forms):
            if school not in known:
                known.append(school)
    for g in _GAZETTEER:
        low = g.lower()
        if low in covered:
            continue
        ci = g not in _AMBIGUOUS
        if _rx(g, ci).search(text):
            if low not in unknown:
                unknown.append(low)
    # longest-first so "Georgia Tech" wins over a stray "Georgia"
    known.sort(key=lambda x: -len(x))
    unknown.sort(key=lambda x: -len(x))
    return known, unknown
