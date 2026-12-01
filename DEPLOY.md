# Deploy V1 Erudite

**Status: deployed and live.**

| | |
|---|---|
| **Live** | **https://v1-erudite.vercel.app** |
| Repo | https://github.com/realsamiul/V1Erudite (public) |
| Vercel project | `v1-erudite` · `prj_tgjJcEgHD5Pz2OKqhxRkdc7oUvcu` |
| Team | `sams-projects-c5f1c444` · `team_QfauLvv6zMdHc4LjLYEsndw6` |
| Branch | `main` — every push to `main` auto-deploys to production |

Both tokens are exported from `~/.bashrc` **above** the `[ -z "$PS1" ] && return` guard, so
non-interactive shells (scripts, `ssh host cmd`, CI) inherit them as well.

---

## Verify it is healthy

```bash
curl -s https://v1-erudite.vercel.app/api/health
# {"ok":true,"rows":184,"schools":["aid","duke","essay","mit","nyu","princeton","usapp","visa","williams"],"model_enabled":true}

curl -s -X POST https://v1-erudite.vercel.app/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"What does Princeton cost?"}' | head -c 400
```

Expected: `$94,624` with a `Sources:` block, or a cited refusal. Never a number without a source.

---

## Deploy a change

```bash
cd /root/Erudite/V1Erudite
git add -A
git commit -m "..."
git push "https://x-access-token:$GITHUB_TOKEN@github.com/realsamiul/V1Erudite.git" main
```

Vercel picks it up automatically. To watch or trigger manually:

```bash
# list recent deployments
curl -s -H "Authorization: Bearer $VERCEL_TOKEN" \
  "https://api.vercel.com/v6/deployments?projectId=prj_tgjJcEgHD5Pz2OKqhxRkdc7oUvcu&limit=3&teamId=$VERCEL_TEAM_ID"

# trigger a production deploy of a specific commit
curl -s -X POST "https://api.vercel.com/v13/deployments?teamId=$VERCEL_TEAM_ID" \
  -H "Authorization: Bearer $VERCEL_TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"v1-erudite","project":"prj_tgjJcEgHD5Pz2OKqhxRkdc7oUvcu","target":"production",
       "gitSource":{"type":"github","repoId":1479222248,"ref":"main","sha":"<SHA>"}}'
```

---

## Environment variables

Set on the Vercel project for Production, Preview and Development:

| Name | Value | Required |
|---|---|---|
| `COMMANDCODE_API_KEY` | your `user_…` key | no — omit and the product runs composer-only |
| `ERUDITE_MODEL` | `deepseek/deepseek-v4.1-flash` | no (default) |
| `ERUDITE_EFFORT` | `max` | no (default) |
| `ERUDITE_MAX_TOKENS` | `2000` | no (default) |
| `ERUDITE_ZDR` | `1` | no (default) |

> **Never set `ERUDITE_MODEL` to `deepseek/deepseek-v4.1-flash-fast`.** It rejects
> `x-cmd-zdr: 1` with a 422 ("This model has no zero-data-retention upstream"). The canonical
> model honours the header, runs at p50 ~2.3s locally and ~4s through Vercel, and gets a
> 99.5% cache hit on a long stable prefix.

---

## How the build works

```
vercel.json
  buildCommand : python3 tools/prepare_ledger.py   -> data/ledger.tsv
  builds       : api/index.py via @vercel/python
  routes       : /(.*) -> api/index.py
```

`data/PROVENANCE.tsv` is committed; `data/ledger.tsv` is regenerated on every build, so the
sanitised runtime ledger can never drift from the corpus. `functions` and `builds` are
mutually exclusive in `vercel.json` — do not add both.

**Files layout on Vercel:**

```
api/index.py            entry point, exports `app`
erudite_v1/app.py       FastAPI
erudite_v1/*.py         agent, guard, compose, format, retrieve, ledger, lexicon
data/PROVENANCE.tsv     corpus (committed)
data/ledger.tsv         generated at build time
vercel.json             build + route config
```

---

## Deployment protection

Vercel Authentication was **disabled** for this project so students can reach it. If it is
ever re-enabled (Vercel → Project → Settings → Deployment Protection), every route returns
`302` to an SSO wall and the API returns `401`.

```bash
# check and disable
curl -s -X PATCH "https://api.vercel.com/v9/projects/prj_tgjJcEgHD5Pz2OKqhxRkdc7oUvcu?teamId=$VERCEL_TEAM_ID" \
  -H "Authorization: Bearer $VERCEL_TOKEN" -H 'Content-Type: application/json' \
  -d '{"ssoProtection":null,"passwordProtection":null}'
```

---

## Custom domain

The project answers on `v1-erudite.vercel.app`. To attach your own:

```bash
curl -s -X POST "https://api.vercel.com/v10/projects/prj_tgjJcEgHD5Pz2OKqhxRkdc7oUvcu/domains?teamId=$VERCEL_TEAM_ID" \
  -H "Authorization: Bearer $VERCEL_TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"erudite.example.com"}'
```

Then point a CNAME at `cname.vercel-dns.com`. Vercel issues the certificate automatically.

---

## Rollback

Every deployment is immutable.

```bash
curl -s -X POST "https://api.vercel.com/v9/projects/prj_tgjJcEgHD5Pz2OKqhxRkdc7oUvcu/rollback?teamId=$VERCEL_TEAM_ID" \
  -H "Authorization: Bearer $VERCEL_TOKEN" -H 'Content-Type: application/json' \
  -d '{"deploymentId":"<previous-id>"}'
```

Or promote an earlier deployment in the dashboard.

---

## Local run

```bash
cd /root/Erudite/V1Erudite
pip install -r requirements.txt
python3 tools/prepare_ledger.py
export COMMANDCODE_API_KEY=...      # optional; omit for composer-only
./run.sh                            # http://127.0.0.1:8000
python3 -m tests.run_v1             # 49 assertions, no API key required
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `302` on every route, `401` on the API | Deployment Protection | disable SSO protection for the project |
| `422 no zero-data-retention upstream` | `ERUDITE_MODEL` is a `-fast` variant | use `deepseek/deepseek-v4.1-flash` |
| `MODEL_NOT_IN_PLAN` | model above the plan tier | the key's plan allows DeepSeek V4/V4.1, Kimi K3, GLM, Gemini 3.8 Flash, MiniMax, Qwen, Grok, Claude Haiku/Sonnet. Not GPT-5.5, GPT-6.2, Gemini 4, Opus 5.5 |
| `ledger missing` | build step did not run | commit `data/ledger.tsv` with `git add -f`, or keep `buildCommand` in `vercel.json` |
| answers, but always `composer` | no `COMMANDCODE_API_KEY`, or the call failed | check `/api/health` → `model_enabled`, and the `events` array in the chat response |
