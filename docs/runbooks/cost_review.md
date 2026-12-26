# Monthly Cost Review

## Overview

A solo-operator checklist to catch cost drift before it compounds. Run this once a month (first week is fine — most dashboards report the prior calendar month).

**The Idiot Index** (from `docs/BUILD_PLAN_80_to_100.md` §1):

```
cost of current solution ($/month + maintenance hours)
────────────────────────────────────────────────────────
cost of simplest possible solution (raw compute + storage)
```

If a cost center's ratio is **> 3x**, you're paying for process, not value — flag it below.

---

## 1. What to check

| Cost center | Where to look | Baseline (see plan §8/S8-3) | Red flag |
|---|---|---|---|
| Modal GPU-seconds | Modal dashboard → Usage | ~$0.06/render variant, ~$0.36/match (6 clips × 3 variants) | GPU-seconds growing faster than render volume (jobs/exports in `/health` or DB) — points at an un-optimized worker, not more usage |
| R2 storage growth | Cloudflare dashboard → R2 → bucket metrics | $0.015/GB/mo, zero egress | Storage growing faster than active tenants — check whether the retention policy (`docs/BUILD_PLAN_80_to_100.md` §S6-2 retention) is actually running |
| Neon compute hours | Neon dashboard → Usage | ~$19/mo baseline (per plan) | Compute hours spiking outside deploy/migration windows — usually a runaway query or missing index |
| Upstash Redis commands | Upstash dashboard → Usage | ~$5/mo baseline | Command count far above `(jobs created × queue ops)` — check for a polling loop instead of the WebSocket/event path |
| Anthropic token spend | Anthropic Console → Usage, cost + cache hit rate | Prompt caching should cut cost ~80% (plan §8 risk register) | Cache hit rate dropping, or spend not falling when `FF_ENABLE_LLM_ENRICHMENT` is off for most tenants |
| Vercel bandwidth | Vercel dashboard → Usage | $20/mo (Pro plan) | Bandwidth spike not matching traffic — check for unoptimized images/video previews served from Vercel instead of R2 |

Pull actual dependency status alongside the dashboards with `scripts/diagnose.py` — it confirms Redis/Postgres/R2/Modal/Stripe/Anthropic are configured and reachable, so a cost spike isn't hiding a misconfiguration (e.g., a service silently falling back to a more expensive path).

---

## 2. Idiot Index pass

For each cost center, fill in the ratio. "Simplest possible" is a real number, not a guess — use the cheapest viable raw-compute equivalent.

| Cost center | Current $/mo | Simplest-solution $/mo | Ratio | Flag (>3x)? |
|---|---|---|---|---|
| Modal GPU workers | | raw GPU spot instance $/hr × expected hours | | |
| R2 storage | | raw object storage at cost (R2 already is close to floor — expect ~1x) | | |
| Neon Postgres | | a $5-10/mo managed Postgres droplet | | |
| Upstash Redis | | a $5-10/mo managed Redis instance | | |
| Anthropic API | | deterministic-fallback-only cost (i.e., $0 — is LLM enrichment earning its keep?) | | |
| Vercel | | a $0 static host (Cloudflare Pages/Netlify free tier) for what's actually static | | |

Anything flagged >3x gets one line in the "Actions" section below — not a redesign, just a decision (renegotiate, replace, or accept because the maintenance-hours savings justify it).

---

## 3. Monthly checklist

- [ ] `scripts/diagnose.py` run — all critical checks (Postgres, Redis, FFmpeg) pass, R2/Modal/Stripe/Anthropic/Firebase configured as expected
- [ ] Modal GPU-seconds pulled and compared to render/export volume for the month
- [ ] R2 storage growth checked against active tenant count and retention policy
- [ ] Neon compute hours checked for spikes outside known deploy/migration windows
- [ ] Upstash command count checked against expected queue traffic
- [ ] Anthropic spend + prompt-cache hit rate checked (Console → Usage)
- [ ] Vercel bandwidth checked against traffic
- [ ] Idiot Index table above filled in; anything >3x has an action below
- [ ] Cost per pipeline run re-estimated and compared to the plan's <$0.50 target

---

## 4. Actions

Only fill this in when something was flagged — this section stays empty in a clean month.

```
Cost center: ______________________
Ratio:       ______________________
Decision:    [ ] Accept (justify: ________________)
             [ ] Renegotiate / change tier
             [ ] Replace with simpler solution — tracked in: ________________
```

**Sign-off:**
```
Reviewed by: _______________
Month:       _______________
```
