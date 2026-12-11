"""E-mail: the password reset and address verification letters, in the user's language.

Sent through Brevo's HTTP API (port 443): Render's free services block the SMTP ports
(25, 465, 587), so an SMTP client would just time out there. Without BREVO_API_KEY and
MAIL_FROM nothing is sent; `enabled()` tells the routes, and they tell the user.

Brevo's free plan sends 300 letters a day for the whole service. Anyone can type someone
else's address into the registration form, so verification letters alone could use that up
and leave nothing for people who forgot their password: each kind of letter has its own
daily share (MAIL_DAILY_VERIFY, MAIL_DAILY_RESET)."""
import html
import os
from datetime import datetime, timezone

import httpx
import structlog

from app.config import settings
from app.security import mask_email
from app.services import cache_service

logger = structlog.get_logger().bind(service="mail")

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
DAILY = {
    "verify": int(os.getenv("MAIL_DAILY_VERIFY", "150")),
    "reset": int(os.getenv("MAIL_DAILY_RESET", "120")),
}
LANGS = ("uk", "en", "it", "sk")


def enabled() -> bool:
    return bool(settings.brevo_api_key and settings.mail_from)


def within_budget(kind: str) -> bool:
    """Counts one letter of this kind for today; False once today's share is used up.
    Redis unreachable: the letter goes out (Brevo's own cap still holds)."""
    key = f"mailday:{kind}:{datetime.now(timezone.utc):%Y-%m-%d}"
    try:
        r = cache_service.r
        r.set(key, 0, ex=2 * 24 * 3600, nx=True)
        return int(r.incr(key)) <= DAILY[kind]
    except Exception:
        return True


def link(kind: str, token: str) -> str:
    # The token goes after #: browsers do not send that part to the server, so it never
    # lands in access logs or in a Referer header
    return f"{settings.public_url.rstrip('/')}/auth.html#{kind}={token}"


# ── letters ──────────────────────────────────────────────────────────────────
TEXTS = {
    "reset": {
        "uk": ("Відновлення пароля MLGR",
               "Хтось (сподіваємось, ви) попросив змінити пароль до акаунта MLGR з цією адресою.",
               "Задати новий пароль",
               "Посилання діє годину і спрацює один раз. Якщо ви нічого не просили, просто "
               "проігноруйте цей лист: пароль лишиться тим самим."),
        "en": ("Reset your MLGR password",
               "Someone (hopefully you) asked to change the password of the MLGR account with this address.",
               "Set a new password",
               "The link works for an hour and only once. If you did not ask for it, ignore this "
               "letter: your password stays the same."),
        "it": ("Reimposta la password di MLGR",
               "Qualcuno (speriamo tu) ha chiesto di cambiare la password dell’account MLGR con questo indirizzo.",
               "Imposta una nuova password",
               "Il link vale un’ora e funziona una sola volta. Se non l’hai chiesto tu, ignora "
               "questa e-mail: la password resta la stessa."),
        "sk": ("Obnovenie hesla do MLGR",
               "Niekto (dúfame, že vy) požiadal o zmenu hesla k účtu MLGR s touto adresou.",
               "Nastaviť nové heslo",
               "Odkaz platí hodinu a funguje iba raz. Ak ste o nič nežiadali, tento e-mail "
               "ignorujte: heslo zostane rovnaké."),
    },
    "verify": {
        "uk": ("Підтвердьте пошту для MLGR",
               "Цю адресу вказали під час реєстрації в MLGR. Підтвердьте, що вона ваша: "
               "так ніхто інший не зможе нею скористатися, а ви зможете відновити пароль.",
               "Підтвердити пошту",
               "Посилання діє 3 дні. Якщо ви не реєструвалися в MLGR, проігноруйте цей лист."),
        "en": ("Confirm your e-mail for MLGR",
               "This address was used to sign up for MLGR. Confirm that it is yours, so that nobody "
               "else can use it and you can always reset your password.",
               "Confirm my e-mail",
               "The link works for 3 days. If you did not sign up for MLGR, ignore this letter."),
        "it": ("Conferma la tua e-mail per MLGR",
               "Questo indirizzo è stato usato per registrarsi a MLGR. Conferma che è tuo: così "
               "nessun altro potrà usarlo e potrai sempre reimpostare la password.",
               "Conferma l’e-mail",
               "Il link vale 3 giorni. Se non ti sei registrato a MLGR, ignora questa e-mail."),
        "sk": ("Potvrďte svoj e-mail pre MLGR",
               "Táto adresa bola zadaná pri registrácii do MLGR. Potvrďte, že je vaša: nikto iný ju "
               "tak nebude môcť použiť a vy si vždy budete môcť obnoviť heslo.",
               "Potvrdiť e-mail",
               "Odkaz platí 3 dni. Ak ste sa do MLGR neregistrovali, tento e-mail ignorujte."),
    },
}


def compose(kind: str, lang: str, url: str) -> tuple[str, str, str]:
    """(subject, plain text, html) of a letter."""
    subject, intro, button, outro = TEXTS[kind][lang if lang in LANGS else "uk"]
    text = f"{intro}\n\n{button}: {url}\n\n{outro}\n\nMLGR"
    href = html.escape(url, quote=True)
    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;'
        'color:#1a1a1a;max-width:520px">'
        f'<p>{html.escape(intro)}</p>'
        f'<p style="margin:28px 0"><a href="{href}" style="background:#4f46e5;color:#fff;'
        'padding:12px 22px;border-radius:8px;text-decoration:none;font-weight:600">'
        f'{html.escape(button)}</a></p>'
        f'<p style="font-size:13px;color:#555">{html.escape(outro)}</p>'
        f'<p style="font-size:12px;color:#888;word-break:break-all">{href}</p>'
        '<p style="font-size:13px;color:#555">MLGR</p></div>'
    )
    return subject, text, body


def send(to: str, kind: str, lang: str, token: str) -> bool:
    """Sends one letter; never raises (it runs after the response, nobody could catch it)."""
    if not enabled():
        logger.warning("mail_not_configured", kind=kind, to=mask_email(to))
        return False
    if not within_budget(kind):
        logger.error("mail_daily_share_used", kind=kind, to=mask_email(to))
        return False
    subject, text, body = compose(kind, lang, link(kind, token))
    payload = {
        "sender": {"name": settings.mail_from_name, "email": settings.mail_from},
        "to": [{"email": to}],
        "subject": subject,
        "htmlContent": body,
        "textContent": text,
        "tags": [kind],
    }
    try:
        res = httpx.post(BREVO_URL, json=payload, timeout=15,
                         headers={"api-key": settings.brevo_api_key, "accept": "application/json"})
    except httpx.HTTPError as exc:
        logger.error("mail_failed", kind=kind, to=mask_email(to), error=type(exc).__name__)
        return False
    if res.status_code >= 300:
        logger.error("mail_rejected", kind=kind, to=mask_email(to), status=res.status_code,
                     detail=res.text[:300])
        return False
    logger.info("mail_sent", kind=kind, to=mask_email(to))
    return True
