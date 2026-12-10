from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    redis_url: str
    secret_key: str
    groq_api_key: str
    # E-mail (password reset, address verification), sent through Brevo's HTTP API: Render's
    # free services block the SMTP ports. Empty key: nothing is sent and both features say so.
    brevo_api_key: str = ""
    mail_from: str = ""
    mail_from_name: str = "MLGR"
    # Links in e-mails are built from this, never from the request's Host header (a forged
    # Host would otherwise send a victim a reset link pointing at the attacker's site)
    public_url: str = "https://mlgr.onrender.com"

    class Config:
        env_file = ".env"

settings = Settings()
