from pathlib import Path

from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app import schemas
from fastapi.staticfiles import StaticFiles
from app.routes_links import router as links_router
from app.routes_groups import router as groups_router

from fastapi.security import OAuth2PasswordRequestForm
from app.routes_auth import register_user, login_user

from app.security import get_current_user
from app import models
from app import auth_limits

app = FastAPI(title="Evenly")
app.include_router(groups_router)
app.include_router(links_router)

AUTH_LIMITS = {"/auth/register": auth_limits.signup_by_source, "/auth/login": auth_limits.login_by_source}
DOCUMENTATION_PATHS = {app.docs_url, app.redoc_url, app.swagger_ui_oauth2_redirect_url}


@app.middleware("http")
async def protect_requests(request: Request, call_next):
    path = request.scope["path"]
    limit = AUTH_LIMITS.get(path) if request.method == "POST" else None
    wait = limit.reserve(auth_limits.client_address(request)) if limit else 0
    if wait:
        response = JSONResponse({"detail": auth_limits.wait_message(wait)}, status_code=429,
                                headers={"Retry-After": str(wait)})
    else:
        response = await call_next(request)
    # The generated API documentation uses external assets and inline initialization.
    # The actual application loads its scripts, styles, and data from this origin.
    policy = "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
    if path not in DOCUMENTATION_PATHS:
        policy += "; default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'"
    response.headers["Content-Security-Policy"] = policy
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/db-check")
def db_check(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"db": "connected"}

@app.post("/auth/register", response_model=schemas.UserOut)
def register(user: schemas.UserCreate, db: Session = Depends(get_db)):
    return register_user(user, db)

@app.post("/auth/login", response_model=schemas.Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    return login_user(form.username, form.password, db)

@app.get("/me", response_model=schemas.UserOut)
def me(current_user: models.User = Depends(get_current_user)):
    return current_user

app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="web")
