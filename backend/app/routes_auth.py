from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app import models, schemas
from app.auth_limits import account_key, login_by_account, wait_message
from app.auth import hash_password

from app.security import create_access_token
from app.auth import verify_password

def register_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == user.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    new_user = models.User(
        name=user.name,
        email=user.email,
        password_hash=hash_password(user.password)
    )

    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That name or email is already registered")
    db.refresh(new_user)

    return new_user

def login_user(email: str, password: str, db: Session):
    key = account_key(email)
    wait = login_by_account.reserve(key)
    if wait:
        raise HTTPException(429, wait_message(wait), headers={"Retry-After": str(wait)})
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user or not user.password_hash or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    login_by_account.clear(key)
    return {"access_token": create_access_token(user.id, user.session_version), "token_type": "bearer"}
