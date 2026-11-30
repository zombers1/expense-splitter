from pathlib import Path

from fastapi import FastAPI, Depends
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

app = FastAPI(title="Expense Splitter")
app.include_router(groups_router)
app.include_router(links_router)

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
