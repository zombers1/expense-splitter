"""Start a persistent, single-process local Expense Splitter."""
import os
from pathlib import Path
import secrets

import uvicorn
from alembic import command
from alembic.config import Config

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    os.chdir(root)
    local = root / ".local"
    local.mkdir(mode=0o700, exist_ok=True)
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{local / 'expenses.sqlite3'}")
    if not os.environ.get("SECRET_KEY"):
        key = local / "session.key"
        try:
            with open(key, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
                stream.write(secrets.token_urlsafe(48))
        except FileExistsError:
            pass
        os.environ["SECRET_KEY"] = key.read_text()
    port = int(os.getenv("PORT", "8000"))
    os.environ.setdefault("APP_BASE_URL", f"http://127.0.0.1:{port}")
    if not os.getenv("SMTP_HOST"):
        os.environ.setdefault("LOCAL_MAIL_DIR", str(local / "mail"))
    command.upgrade(Config(str(root / "alembic.ini")), "head")
    uvicorn.run("app.main:app", host="127.0.0.1", port=port)
