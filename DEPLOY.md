# Deploy V1 Erudite

Two tokens are needed. **Both were expired when this was written** — check them first.

## 0. Check the tokens

```bash
# GitHub: must return your login, not 401
curl -s -H "Authorization: Bearer $GITHUB_TOKEN" https://api.github.com/user | head -3

# Vercel: must return a user object, not 403
curl -s -H "Authorization: Bearer $VERCEL_TOKEN" https://api.vercel.com/v2/user | head -3
```

If either returns an error, regenerate it and re-export before continuing:

| Token | Where |
|---|---|
| `GITHUB_TOKEN` | github.com → Settings → Developer settings → Personal access tokens → Fine-grained. Needs **Contents: read & write** on the target repo. |
| `VERCEL_TOKEN` | vercel.com/account/tokens. Scope it to the team that owns the project. |

## 1. GitHub

The repo `realsamiul/erudite-adviser` exists and is public. Push V1 as its own directory or its own repo.

**Option A — its own repo (cleaner):**

```bash
cd V1Erudite
git init
git add -A
git commit -m "V1 Erudite: citation-gated admissions counselor"
git branch -M main
git remote add origin https://github.com/realsamiul/V1Erudite.git
git push -u origin main
```

Create the empty repo first:

```bash
curl -s -X POST https://api.github.com/user/repos \
  -H "Authorization: Bearer $GITHUB_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  -d '{"name":"V1Erudite","private":false,"auto_init":false}'
```

**Option B — a subdirectory of the existing repo:** commit and push as normal. Then set **Root Directory** to `V1Erudite` in the Vercel project settings.

## 2. Vercel

```bash
cd V1Erudite
npx vercel --token "$VERCEL_TOKEN" --yes --prod
```

Or from the dashboard: **New Project → import repo → Framework Preset: Other → Root Directory: `V1Erudite`** (only for Option B).

The included `vercel.json` does the rest:

```json
{
  "buildCommand": "python3 tools/prepare_ledger.py",
  "builds": [{ "src": "api/index.py", "use": "@vercel/python" }],
  "routes": [{ "src": "/(.*)", "dest": "api/index.py" }]
}
```

`data/PROVENANCE.tsv` is committed; `data/ledger.tsv` is generated at build time, so the sanitised ledger can never drift from the corpus.

## 3. Environment variables

Set these in **Vercel → Project → Settings → Environment Variables** (Production, Preview and Development):

| Name | Value | Required |
|---|---|---|
| `COMMANDCODE_API_KEY` | your key (`user_…`) | **no** — omit and the product runs composer-only |
| `ERUDITE_MODEL` | `deepseek/deepseek-v4.1-flash` | no (default) |
| `ERUDITE_EFFORT` | `max` | no (default) |
| `ERUDITE_MAX_TOKENS` | `2000` | no (default) |
| `ERUDITE_ZDR` | `1` | no (default) |

> **Never set `ERUDITE_MODEL` to `deepseek/deepseek-v4.1-flash-fast`.** It rejects `x-cmd-zdr: 1` with a 422 ("no zero-data-retention upstream"). The canonical model honours the header.

CLI equivalent:

```bash
npx vercel env add COMMANDCODE_API_KEY production --token "$VERCEL_TOKEN"
npx vercel env add ERUDITE_MODEL production --token "$VERCEL_TOKEN"   # value: deepseek/deepseek-v4.1-flash
npx vercel env add ERUDITE_EFFORT production --token "$VERCEL_TOKEN"  # value: max
```

## 4. Verify the deployment

```bash
URL=https://<your-project>.vercel.app

curl -s $URL/api/health
# {"ok":true,"rows":184,"schools":[...],"model_enabled":true}

curl -s $URL/api/coverage

curl -s -X POST $URL/api/chat -H 'Content-Type: application/json' \
  -d '{"message":"What does Princeton cost?"}' | head -c 600
```

Expected: a `$94,624` answer with a `Sources:` block, or a cited refusal. Never a number without a source.

## 5. If the ledger build fails on Vercel

The build step writes `data/ledger.tsv`. If the filesystem is read-only at build time on your plan, commit the generated file instead:

```bash
python3 tools/prepare_ledger.py      # locally
git add -f data/ledger.tsv           # -f because it is gitignored
git commit -m "commit generated ledger"
```

and remove `"buildCommand"` from `vercel.json`.

## 6. Rollback

`npx vercel rollback --token "$VERCEL_TOKEN"` or promote a previous deployment in the dashboard. Every deployment is immutable, so a bad ledger build never overwrites a good one.

## 7. Local run

```bash
pip install -r requirements.txt
python3 tools/prepare_ledger.py
export COMMANDCODE_API_KEY=...       # optional
./run.sh                             # http://127.0.0.1:8000
python3 -m tests.run_v1              # 49 assertions
```
