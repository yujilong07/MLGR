<div align="center">

<a href="https://mlgr.onrender.com"><img src="docs/assets/banner.png" alt="MLGR — formatted academic reports with AI"></a>

# <img src="docs/assets/logo.svg" width="38" align="top" alt=""> MLGR

**Лабораторні, реферати й курсові за ДСТУ 3008:2015 — за хвилини, а не за вечір.**

Write the content; MLGR builds a properly formatted `.docx`, PDF or LaTeX document,
and AI drafts the introduction and the conclusion from your own work.
In Ukrainian, English, Italian or Slovak, formatted the way that country expects.

<a href="https://mlgr.onrender.com"><img src="https://img.shields.io/badge/▶%20Try%20it%20live-mlgr.onrender.com-ec4899?style=for-the-badge&labelColor=2b2040" alt="Try it live"></a>

[![CI](https://github.com/yujilong07/MLGR/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/yujilong07/MLGR/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](backend/requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)](https://neon.tech)
[![Redis](https://img.shields.io/badge/Redis-queue_&_limits-DC382D?logo=redis&logoColor=white)](https://redis.io)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![Security policy](https://img.shields.io/badge/security-policy-2563eb)](SECURITY.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-0a0a0b)](LICENSE)

[Live app](https://mlgr.onrender.com) · [Features](#features) · [Demo](#demo) · [Quick start](#quick-start) · [Architecture](#architecture) · [Configuration](#configuration) · [Contributing](#contributing) · [Security](SECURITY.md)

<br>

<img src="docs/assets/demo-landing.gif" width="900" alt="MLGR landing page">

</div>

---

## Features

<table>
<tr>
<td width="50%" valign="top">

### 📝 Four kinds of work
- **Лабораторна / практична** with the purpose of the work, steps and results
- **Реферат** with an introduction and local numbering
- **Курсова робота / проєкт** with a task sheet, calendar plan, abbreviations (sorted, in two columns), four heading levels (1.1.1.1) and appendices А, Б, В… — a ready PDF document can go into an appendix page by page
- **Кваліфікаційна (дипломна) робота** with its title page, a task sheet numbered as one page, a РЕФЕРАТ whose pages, tables, figures, sources and appendices are counted for you, and «Висновки до розділу» in the contents
- Title pages for **27 universities and colleges** and for **schools**, filled from your saved profile

</td>
<td width="50%" valign="top">

### ✍️ An editor made for reports
- Text, code, formulas and tables in **any order** inside a section
- Inline math `$…$`, a formula toolbar, and **Python → LaTeX** (latexify, the code is never run)
- Paste a table straight from **Excel / Google Sheets**
- Screenshots with captions, an explanation under the figure, order and a lightbox, stored safely in the database
- Formulas without a number, nested lists with their own indents
- **LaTeX mode**: edit the whole work as LaTeX source, switch back any time

</td>
</tr>
<tr>
<td valign="top">

### 🤖 AI that reads your work
- **Introduction**: relevance, aim and tasks, written from your sections
- **Conclusion**: streamed live, written from the whole report; long works are summarised part by part first
- Never invents facts, numbers or sources that are not in your work
- Groq `gpt-oss-120b`, with a fallback model and caching

</td>
<td valign="top">

### 📄 Documents that pass the norm control
- **DOCX** with a real table of contents: page numbers come from the actual PDF layout
- **PDF** preview rendered on the server
- **LaTeX** export as a `.zip` ready for Overleaf
- Times New Roman 14, 1.5 spacing, margins, numbered figures / tables / formulas / listings, all per ДСТУ 3008:2015
- A table that goes on to the next page repeats its header under «Продовження таблиці N» — in PDF, Word and LaTeX
- **Text check**: finds «45%» and «5кг», «0.75», «12500», signs = < > in the text, a list without a colon, figures, tables, formulas and sources never referred to, sources out of order; a click takes you to the place

</td>
</tr>
<tr>
<td valign="top">

### 👀 See it as you write
- A **live A4 page** next to the form follows the field you are editing
- The **document window** works like an online Word: edit the text right on the pages
- An optional **guided tour** for first-time users

</td>
<td valign="top">

### 🌍 Four languages, four standards
- Interface in **Українська · English · Italiano · Slovenčina**, picked from the browser, switchable on every page
- Each report has its own **document language** and **formatting standard**:
  ДСТУ 3008:2015 (Ukraine), Italian university conventions (frontespizio, *Figura 1:*), international APA-like,
  Slovak university conventions (titulný list, *Obrázok 1:*, references by STN ISO 690)
- They are chosen separately: an English-taught programme at a Ukrainian university writes in English, formatted by ДСТУ
- Headings, captions, title pages and AI text follow the document's language

</td>
</tr>
<tr>
<td valign="top" colspan="2">

### 🛡️ Built to run in production
- Build queue with limited concurrency and a place-in-queue indicator
- Stateless web service: scale it out behind a load balancer
- Strict CSP, rate limits, quotas, size limits: see [SECURITY.md](SECURITY.md)
- Password reset and e-mail verification by single-use links (Brevo's free HTTP API); a reset signs out every other device
- 200+ tests and CI on every push

</td>
</tr>
</table>

---

## Demo

<div align="center">

**Write a section: formulas render as you type, and the page on the right follows**

<img src="docs/assets/demo-editor.gif" width="900" alt="Editor with live preview">

<br><br>

**The conclusion is written from your report, word by word**

<img src="docs/assets/demo-conclusion.gif" width="900" alt="AI conclusion streaming">

<br><br>

**The document window: edit on the pages, then check the real PDF**

<img src="docs/assets/demo-document.gif" width="900" alt="Document window and PDF preview">

</div>

---

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) with Docker Compose and a free
[Groq API key](https://console.groq.com).

```bash
git clone git@github.com:yujilong07/MLGR.git
cd MLGR
```

Create `backend/.env`:

```env
DATABASE_URL=postgresql://postgres:postgres@postgres:5432/lab_report_db
REDIS_URL=redis://redis:6379
SECRET_KEY=change-me          # openssl rand -hex 32
GROQ_API_KEY=your-groq-api-key
# optional: password reset and e-mail verification (free Brevo account, see SECURITY.md)
# BREVO_API_KEY=...
# MAIL_FROM=you@example.com
```

```bash
docker compose up --build
```

| Service | URL |
|---|---|
| App | http://localhost:3000 |
| API docs | http://localhost:8000/docs |

### Tests

```bash
cd backend
python -m venv venv && . venv/bin/activate
pip install -r requirements.txt
pytest
```

---

## Architecture

```mermaid
flowchart LR
    B["🌐 Browser<br/>vanilla JS · KaTeX · pdf.js"] -->|"HTTPS /api"| W["⚡ FastAPI<br/>uvicorn"]
    W --> DB[("🐘 PostgreSQL<br/>reports · images · built files")]
    W --> R[("🧰 Redis<br/>build queue · rate limits · cache")]
    W -->|"no worker: in-process pool"| G["📄 Document builder<br/>python-docx · WeasyPrint"]
    R -. "Celery worker (optional)" .-> G
    G --> DB
    W --> AI["🤖 Groq API"]
```

| Layer | Technology |
|---|---|
| Frontend | Vanilla JS, HTML, CSS · KaTeX · pdf.js |
| API | FastAPI · SQLModel · Alembic · slowapi |
| Documents | python-docx (OMML equations) · WeasyPrint · latex2mathml · ziamath · latexify-py |
| Jobs | in-process pool or Celery · Redis |
| Data | PostgreSQL (Neon) · Redis |
| AI | Groq (OpenAI-compatible API) |
| Deploy | Docker · Render (single service) or Docker Compose + Caddy |

### Project structure

```
MLGR/
├── backend/
│   ├── app/
│   │   ├── routes/        # auth, reports, generation, LaTeX, uploads
│   │   ├── services/      # docx / pdf / LaTeX builders, AI, build queue, templates;
│   │   │                  # locale.py: document languages and formatting standards
│   │   ├── models/        # SQLModel tables
│   │   ├── schemas/       # request / response models with size limits
│   │   ├── security.py    # CSP and security headers, request size limit, client IP
│   │   └── main.py
│   ├── migrations/        # Alembic
│   └── tests/
├── frontend/              # landing, auth, dashboard, editor
│   ├── i18n.js            # interface language: translates the pages as they render
│   └── i18n-dict.js       # [Ukrainian, English, Italian, Slovak] for every interface string
├── deploy/                # Caddyfile, .env example for a VPS
├── docs/assets/           # logo, demo GIFs
├── Dockerfile             # Render: API + frontend in one container
├── docker-compose.yml     # local development
└── docker-compose.prod.yml
```

---

## Configuration

The web service keeps no state of its own: build jobs live in Redis, built `.docx` / `.pdf`
files and images live in the database (the local disk is only a cache), so it can run as
several instances behind a load balancer. A build takes several CPU seconds and 0.1–0.3 GB
of RAM, so builds are queued and the editor shows the user's place in the queue.

| Variable | Default | What it does |
|---|---|---|
| `GENERATION_CONCURRENCY` | `2` | Builds running at once per web process (when there is no Celery worker) |
| `GENERATION_MAX_QUEUE` | `40` | Queued builds before `/generate` answers 503 |
| `GENERATED_TTL_HOURS` | `24` | How long built files stay in the database (they are rebuilt before every download) |
| `WEB_CONCURRENCY` | `1` | uvicorn worker processes |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `10` / `10` | Database connections per process |
| `RATE_LIMIT_STORAGE_URI` | `REDIS_URL` | `memory://` keeps rate limits per process |
| `GROQ_MODEL` / `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-120b` / `openai/gpt-oss-20b` | The fallback is used when the main model hits its Groq limit |
| `AI_MAX_RETRIES` / `AI_TIMEOUT_SECONDS` | `3` / `120` | Retries on 429 / 5xx, request timeout |

Security settings (client IP header, CORS, quotas, size limits) are listed in
[SECURITY.md](SECURITY.md#settings).

<details>
<summary><b>Deployment notes</b></summary>

- **One service, no worker** (`CELERY_TASK_ALWAYS_EAGER=true`, the root `Dockerfile`, Render):
  builds run inside the web process, `GENERATION_CONCURRENCY` at a time. Keep it at 1–2 on 512 MB.
- **With a worker** (`docker-compose.prod.yml`): builds go to Celery, and the worker's
  `--concurrency` sets how many run at once.
- **Several processes or instances**: point `DATABASE_URL` at Neon's pooled host
  (`…-pooler.…neon.tech`). Every process opens up to `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections.
- `/health` touches neither the database nor Redis, so an uptime pinger can keep a free Render
  service awake without waking Neon. `/health/ready` checks both, for a load balancer or Kubernetes.
- Migrations run on start (`alembic upgrade head`).

</details>

---

## Contributing

```
master            production: Render deploys every push
 └── develop      integration: everything is tested together here
      ├── feature/<name>   new features
      ├── fix/<name>       bug fixes
      └── docs/<name>      documentation
```

1. Branch off `develop`: `git switch -c feature/my-change develop`
2. Open a pull request into `develop`; CI runs the tests on every push and pull request.
3. When `develop` is stable, a pull request `develop → master` releases it.
4. Urgent production fixes: a `fix/*` branch from `master`, merged into `master` and then into `develop`.

**Translations.** The pages and `app.js` are written in Ukrainian; [`frontend/i18n-dict.js`](frontend/i18n-dict.js)
holds `[Ukrainian, English, Italian, Slovak]` for each string (`{0}` marks a part that changes). Open a page with
another interface language and run `i18n.missing` in the console to list what is not translated yet.
Words that go into the documents live in [`backend/app/services/locale.py`](backend/app/services/locale.py).

Dependencies are pinned in [`backend/requirements.txt`](backend/requirements.txt), so CI and
production install exactly the versions the tests ran with. Update them on purpose: upgrade a
package, run the tests, pin the new version.

---

<div align="center">

<img src="docs/assets/mascot.svg" width="72" alt=""><br>

[mlgr.onrender.com](https://mlgr.onrender.com) · [MIT License](LICENSE) · made for students who would rather learn than fight with margins

</div>
