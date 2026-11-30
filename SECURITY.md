# Security

## Reporting a vulnerability

Please report it privately through **Security → Report a vulnerability** on this repository
instead of opening a public issue. Include the steps to reproduce; you will get an answer
within a few days.

## What the service protects against

| Threat | Protection |
|---|---|
| Reading someone else's reports, images or files | Every route checks that the report belongs to the signed-in user |
| SQL injection | Database access goes through the ORM only |
| Password guessing | bcrypt hashes; 5 logins / minute per address; an account is locked for 15 minutes after 10 failed logins |
| Forged client addresses | Rate limits use `True-Client-IP` set by Render's Cloudflare edge, not the client-controlled `X-Forwarded-For` |
| Account farming, CPU exhaustion | Registration: 10 / minute and 50 / hour per address, 30 / minute for the whole service |
| Draining the shared AI quota | 10 / minute and 100 / day per user for every AI feature |
| Server out of memory | Requests over 5 MB (images: 16 MB) are refused before they are read; images over 40 megapixels are refused before decoding |
| Filling the database | Size limits on every report field; at most 300 reports per user, 150 images per report, 300 MB of images per user |
| Tokens leaking through logs | Streams (EventSource) use a separate one-minute token that opens streams only |
| XSS | User content is escaped everywhere; a Content-Security-Policy allows no inline scripts and no `eval`; CDN scripts are pinned with Subresource Integrity |
| Clickjacking | `frame-ancestors 'none'` and `X-Frame-Options: DENY` |
| Server-side file reads / SSRF through the PDF renderer | WeasyPrint may only read files from the uploads directory, never the network |
| Code execution through formulas | Python → LaTeX parses the code (`ast`) and never runs it; LaTeX is never compiled on the server |
| Cross-site API calls | CORS allows only the configured frontend origins |

Also sent with every response: `X-Content-Type-Options: nosniff`, `Referrer-Policy`,
`Permissions-Policy`, and `Strict-Transport-Security` over HTTPS. The interactive API docs
are switched off in production. Logs never contain passwords and show e-mails masked.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `CLIENT_IP_HEADER` | — (`True-Client-IP` on Render) | Header with the real client address set by a trusted proxy |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Frontend origins allowed to call the API from another origin |
| `API_DOCS` | `true` (`false` on Render) | `/docs`, `/redoc`, `/openapi.json` |
| `MAX_BODY_MB` | `5` | Largest request body (image uploads: 16 MB) |
| `MAX_IMAGE_MEGAPIXELS` | `40` | Largest image, in decoded pixels |
| `MAX_IMAGES_PER_REPORT` | `150` | |
| `MAX_IMAGE_MB_PER_USER` | `300` | Image bytes kept per user |
| `MAX_REPORTS_PER_USER` | `300` | |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCK_MINUTES` | `10` / `15` | Per-account lock after failed logins |

## Known gaps

- E-mail addresses are not verified and there is no password reset yet: both need an
  e-mail provider.
- `python-jose` and `passlib` are no longer actively developed; they are pinned to versions
  without known vulnerabilities for the way they are used here (HS256 tokens, bcrypt).
