# V1 Erudite

A citation-gated admissions and funding counselor for Bangladeshi students applying to US universities.

Every number it gives you is rendered by code from a checked claim, with the source and the date it was checked. When it cannot cite something, it refuses instead of guessing. **The product answers with no API key at all** — the model is a phrasing layer over a deterministic composer.

---

## What it does

| Question | Behaviour |
|---|---|
| "What does Princeton cost?" | Total cost of attendance, its parts, with sources and footnotes |
| "Is MIT need-blind for internationals?" | The published policy, cited |
| "How much is the F-1 visa fee?" | MRV, SEVIS and Integrity fee together, with the checked date |
| "What are Duke's aid deadlines?" | The dates it holds; says so when a date is not published |
| "Where should I start?" | A four-task roadmap, no digits, no promises |
| "What are my chances at MIT?" | Refused. No honest answer exists |
| "Write my essay" | Refused; offers critique instead |
| "Tell me about Harvard" | Refused; names what is covered |
| "Prince ton cost koto?" | Understood — Banglish, typo-tolerant |

---

## Coverage

**199 runtime rows** across 9 wells, from a raw corpus of 385. The other 186 are dropped with a counted reason — see `tools/prepare_ledger.py`.

| Well | Rows | What it holds |
|---|---|---|
| Princeton | 54 | COA and parts, aid policy, deadlines, H6/H2, forms, test policy |
| MIT | 42 | COA, Type A policy, deadlines, H6, admit rates, SAT |
| Duke | 24 | COA (range), need-aware policy, ED, H6, Karsh |
| NYU | 25 | COA, Promise vs H6 coverage, policy |
| Williams | 22 | COA, full-need policy, ED, no-loan |
| visa | 12 | F-1 fees, Dhaka wait, D/S status, 214(b), I-20 funds, refusal rate |
| essay | 8 | Essay standard and critique rules (judgment class) |
| usapp | 4 | Application mechanics |
| aid | 4 | Aid policy and H6 definition |

---

## How the gate works

```
student question
  │
  ├── classify    ghostwriting / odds prediction -> refused before retrieval
  ├── route       one lane: school · visa · usapp · essay · aid
  ├── retrieve    IDF-weighted, school-scoped by claim id, cross-wells never answer school questions
  ├── compose     intent -> topic set -> answer-shaped draft of [C:handle] tokens
  ├── phrase      DeepSeek writes prose using handles only. Never types a number.
  │                 rejected if: no handle · a handle not offered · a digit outside a handle ·
  │                 a promise · an odds claim · ghostwriting · evaluating a named school
  ├── render      code substitutes every value and attaches the footnote
  └── reply
```

**The model never sees a ledger value.** It sees `[C:claim_id] | label | kind | flag`. Numeric drift is impossible by construction, not policed afterwards.

**The deterministic composer is the floor.** If the model is unavailable, fails twice, or returns empty content, the composer draft is served. Empty content is logged as a failure, never surfaced as a refusal.

---

## The ledger is sanitised, and the losses are counted

The raw research ledger contains 385 rows. It is a research index, not a shippable data layer. `tools/prepare_ledger.py` applies nine rules and reports every drop:

```
flattened_table_row        50   "Duke | CSS Profile | 5156 | Required when…" is not a fact
generic_label              40   a claim called "conflict" carries no information
derived_without_parents    26   derived rows with no recorded parents cannot be recomputed
sentence_fragment          27   labels that are the tail of a scraped table cell
slug_value                  8   "translation_and_usd" is not a value a student can act on
type_error                  4   a bool/policy row whose label carries a number ($5,400)
status (non-citable)       16   provisional, stale, corrected, contradicted, refused
tool_scope                  8   which API exposes which field; not a student fact
grade/status mismatch       6   a verified row at grade C
```

It also fixes two shapes rather than dropping them: ranges are split into atomic endpoints, and markdown emphasis is stripped from labels.

**Freshness is derived, never stored empty.** Fees and policy are 12-month facts; CDS statistics are 2-year; only consular wait times and court dockets are weekly. Getting that wrong in the strict direction silently deletes true facts.

---

## Live

**https://v1-erudite.vercel.app** — deployed on Vercel, auto-deploys from `main`.
See `DEPLOY.md` for the token setup, rollback and troubleshooting.

## Run it

```bash
pip install -r requirements.txt
python3 tools/prepare_ledger.py       # builds data/ledger.tsv from the raw corpus
./run.sh                              # http://127.0.0.1:8000
```

Without `COMMANDCODE_API_KEY` the product answers from the composer. With it, `deepseek/deepseek-v4.1-flash` phrases the answer and the gate checks the result.

```bash
python3 -m tests.run_v1               # 49 assertions, no API key required
```

---

## Deploy to Vercel

### Already deployed

The site is live at **https://v1-erudite.vercel.app** and redeploys on every push to `main`.
The steps below are the from-scratch path and the recovery path.

### 1. Push to GitHub

The repo needs to contain `data/PROVENANCE.tsv` (the source corpus) because the build step regenerates `data/ledger.tsv` from it. `data/ledger.tsv` itself is generated and gitignored.

```bash
cd V1Erudite
git init && git add -A && git commit -m "V1 Erudite"
git remote add origin https://github.com/<you>/V1Erudite.git
git push -u origin main
```

### 2. Import on Vercel

New Project → import the repo → **Framework Preset: Other** → leave build/output blank. `vercel.json` routes everything to `api/index.py`.

### 3. Set the environment variable

| Name | Value | Required |
|---|---|---|
| `COMMANDCODE_API_KEY` | your key | no — omit and it runs composer-only |
| `ERUDITE_MODEL` | `deepseek/deepseek-v4.1-flash` | no (default) |
| `ERUDITE_EFFORT` | `max` | no (default) |
| `ERUDITE_ZDR` | `1` | no (default) |

> **Do not use `deepseek/deepseek-v4.1-flash-fast`.** It rejects `x-cmd-zdr: 1` with a 422 ("no zero-data-retention upstream"). The canonical `deepseek/deepseek-v4.1-flash` honours the header and is fast enough (p50 ~2.3s, cache hit 99.5% on a long prefix).

### 4. Build step

Vercel's Python runtime runs no build by default. Either commit `data/ledger.tsv` (remove it from `.gitignore`) or add `"buildCommand": "python3 tools/prepare_ledger.py"` to `vercel.json`. The latter is cleaner: the sanitised ledger is then always generated from the corpus at deploy time.

---

## Design decisions worth knowing

1. **No database.** The conversation lives in the browser. Storing a 17-year-old's family income in a shared SQLite file is a liability this product does not need, and the ledger is read-only.
2. **`x-cmd-zdr: 1` on every model call** that carries student text. Required by the project's own privacy invariant, and it works on the chosen model.
3. **Refusal is a feature.** A cited refusal is better product than a confident guess. Three refusal classes are first-class: not covered, not published, and not answerable (odds).
4. **The evaluative guard is inverted.** Rather than blocklisting warm phrases that never converge, a clause may name a school only to perform a routing act, explain a cited policy, or carry a cite. The six sentences a phrase-list misses — "would be lucky to have you", "a realistic option for someone like you", "your profile fits Harvard well" — are all caught.
5. **One lane at a time.** A cross-cutting well never answers a school question. "What is the visa fee" cannot return a school's cost of attendance because the word "fee" appears in both.

---

## What this does not do

- No admission prediction. Ever.
- No essay writing. Critique only.
- No schools outside the five covered.
- No guidance on Opt/H-1B, transfers, graduate admissions, UK/Canada.
- The essay well has 8 judgment rows and no sample corpus: it can explain what makes an essay work, not quote one.

## Corpus limits, stated plainly

- **199 of 385 rows survive sanitisation.** That is the product's real size, and it is smaller than the research corpus suggests.
- **Visa wait times and D/S status are expired** and refuse correctly. Re-check them before demoing the visa well.
- **Fee figures come from a bundled row** (`visa.fees` holds MRV, SEVIS and the Integrity fee in one cell). All three are shown together so a single cite cannot misattribute one for another, but the row should be atomised in the next data pass.
- **No human has signed off** on any row. The gate proves fidelity to the ledger, not that the ledger is true.
