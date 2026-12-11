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
| Sessions left open | A session token lives an hour; while the user works, requests in its second half bring a fresh one (`X-Session-Token`), so an hour without activity ends the session. Logging out revokes the token |
| Tokens leaking through logs | Streams (EventSource) use a separate one-minute token that opens streams only |
| Forgotten password, stolen session | Reset by an e-mailed link: 32 random bytes, only their SHA-256 stored, one use, an hour; the token sits after `#`, so it never reaches server logs or a `Referer`. A reset ends every older session (a token version in each JWT) and lifts the login lock |
| Finding out who is registered | "Forgot password" answers the same for every address, and the letter goes out after the response |
| Registering with someone else's address | A verification letter at sign-up (a link valid 3 days). The real owner can always take the address back: "forgot password" sends the link to their inbox, and a reset marks the address verified |
| Flooding inboxes, draining the mail quota | One reset letter a minute per account; "forgot password" 5 / minute and 20 / hour per address, 60 / minute for the whole service; each kind of letter has its own daily share of the provider's 300, so sign-ups cannot use up the quota for resets |
| Reset links pointing at another site | Links are built from `PUBLIC_URL`, never from the request's `Host` header |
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
| `BREVO_API_KEY` / `MAIL_FROM` / `MAIL_FROM_NAME` | — / — / `MLGR` | E-mail through Brevo's HTTP API (Render's free services block SMTP). Unset: no letters, and the site says so |
| `PUBLIC_URL` | `https://mlgr.onrender.com` | The site address used in links in letters |
| `MAIL_DAILY_VERIFY` / `MAIL_DAILY_RESET` | `150` / `120` | Letters a day of each kind |

## Known gaps

- Unverified accounts keep working: verification is asked for, not enforced, so a letter
  lost in spam never locks anyone out. A squatted address is recovered with "forgot password".
- Without a domain of its own the service sends from a free address, which Brevo rewrites to
  `@brevosend.com`; some letters may land in spam until a domain is set up and authenticated.
- `python-jose` and `passlib` are no longer actively developed; they are pinned to versions
  without known vulnerabilities for the way they are used here (HS256 tokens, bcrypt).
