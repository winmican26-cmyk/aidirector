# OmegaClips — Deployment Checklist

Run `python start_production.py` first. It will print `DEPLOY PENDING:` warnings for every
item not yet configured. This checklist maps to those warnings.

---

## ✅ Phase 1 — Security blockers (already fixed, verify env vars are set)

- [ ] `STRIPE_SECRET_KEY=sk_live_...` — server refuses to start without this
- [ ] `STRIPE_WEBHOOK_SECRET=whsec_...` — server refuses to start without this
- [ ] `HTTPS_ENABLED=1` — enables `Secure` flag on session cookies + HSTS header
- [ ] `FRONTEND_URL=https://yourdomain.com` — must match your actual domain
- [ ] `ANTHROPIC_API_KEY=sk-ant-...` — required for AI clip detection
- [ ] `DEBUG` env var **not set** (or set to `0`) — if set to `1`, tracebacks leak to clients

---

## ⚠️  Phase 2 — Deploy-pending items (server warns at startup until resolved)

### 1. Rate limiting on auth endpoints
**Warning trigger:** `DEPLOY PENDING: Rate limiting (slowapi) not installed`
**Locations in code:** `server.py` — search `TODO(deploy): add rate limiting`

```bash
pip install slowapi
```

Then in `server.py`:
```python
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Decorate both auth endpoints:
@app.post("/api/auth/login")
@limiter.limit("5/minute")
def login(request: Request, ...):
    ...

@app.post("/api/auth/signup")
@limiter.limit("10/minute")
def signup(request: Request, ...):
    ...
```

---

### 2. Real email-based password reset
**Warning trigger:** `DEPLOY PENDING: EMAIL_PROVIDER not set`
**Location in code:** `server.py` — search `TODO(deploy): replace demo security_code`

Set: `EMAIL_PROVIDER=sendgrid` (or `ses`) and `EMAIL_FROM=noreply@yourdomain.com`

The current endpoint (`/api/auth/reset-demo-password`) accepts a hardcoded demo code
`OMEGACLIPS_DEMO_2026`. Replace it with this flow:

1. Generate a `secrets.token_urlsafe(32)` token
2. Store it in `user_sessions` (or a new `password_reset_tokens` table) with a 15-min expiry
3. Email the user a link: `https://yourdomain.com/reset-password?token=<token>`
4. On submit, verify token + expiry, then call `job_store.update_user_password()`

**SendGrid quickstart:**
```bash
pip install sendgrid
```
```python
import sendgrid
from sendgrid.helpers.mail import Mail

def send_reset_email(to_email: str, reset_url: str) -> None:
    sg = sendgrid.SendGridAPIClient(api_key=os.environ["SENDGRID_API_KEY"])
    message = Mail(
        from_email=os.environ["EMAIL_FROM"],
        to_emails=to_email,
        subject="Reset your OmegaClips password",
        html_content=f'<a href="{reset_url}">Click here to reset your password</a> (expires in 15 minutes)',
    )
    sg.send(message)
```

---

### 3. PostgreSQL database
**Warning trigger:** `DEPLOY PENDING: DATABASE_URL not set`
**Doc:** see `start_production.py` — scaling guidance section

```bash
# Provision a PostgreSQL database (e.g. on Railway, Supabase, AWS RDS)
# Then:
pip install psycopg2-binary

# Set env var:
DATABASE_URL=postgresql://user:password@host:5432/omegaclips
```

The app auto-switches backends when `DATABASE_URL` is set — no code changes needed.
Migrations run automatically on first startup.

---

## 🔒 Phase 3 — Infrastructure (before real-user traffic)

- [ ] Reverse proxy (Nginx or Cloudflare) terminating TLS in front of the Python server
- [ ] Server bound to `127.0.0.1`, not `0.0.0.0` (proxy handles public exposure)
- [ ] `OMEGACLIPS_WORKERS=4` (or match CPU count) — only safe after PostgreSQL is set
- [ ] Automated PostgreSQL backups configured (daily minimum)
- [ ] Error monitoring wired up (Sentry: `pip install sentry-sdk`)
- [ ] Uptime monitoring (e.g. BetterUptime, UptimeRobot) pointed at `/api/health`

---

## 🚀 Final pre-launch command

```bash
# Should print no DEPLOY PENDING warnings if Phase 1 + 2 are done:
HTTPS_ENABLED=1 \
FRONTEND_URL=https://yourdomain.com \
STRIPE_SECRET_KEY=sk_live_... \
STRIPE_WEBHOOK_SECRET=whsec_... \
ANTHROPIC_API_KEY=sk-ant-... \
DATABASE_URL=postgresql://... \
EMAIL_PROVIDER=sendgrid \
SENDGRID_API_KEY=SG.... \
python start_production.py
```

---

## How the warning system works

`server.py → _validate_startup_config()` runs at every startup and prints:
- `DEPLOY PENDING: ...` for Phase 2 items not yet resolved
- `Production config warning: ...` for Phase 1 items misconfigured

These warnings appear in your server logs. Once all items are resolved, startup is clean.
The `TODO(deploy):` comments in `server.py` mark the exact lines to modify.
