import hashlib
import logging
import os
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.auth import hash_password
from app.db import SessionLocal
from app.models import Group, Member, User
from app.routes_groups import Account, DB, Editable

router = APIRouter(tags=["account links"])
RESET_SECONDS = 30 * 60
INVITE_SECONDS = 7 * 24 * 3600


class ResetRequest(BaseModel):
    email: EmailStr


class Link(BaseModel):
    token: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]


class NewPassword(Link):
    password: Annotated[str, Field(min_length=8, max_length=256)]


def digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def mail_settings():
    base = os.getenv("APP_BASE_URL", "").rstrip("/")
    url = urlsplit(base)
    local = os.getenv("LOCAL_MAIL_DIR")
    host = os.getenv("SMTP_HOST")
    if host and url.scheme == "https" and url.hostname and os.getenv("MAIL_FROM"):
        return base, None
    if local and not host and url.hostname in {"localhost", "127.0.0.1", "::1"}:
        return base, Path(local)
    raise HTTPException(503, "Password reset delivery has not been configured")


def deliver_reset(email, token, base, local):
    msg = EmailMessage()
    msg["From"] = os.getenv("MAIL_FROM", "expense-splitter@localhost")
    msg["To"] = email
    msg["Subject"] = "Reset your Expense Splitter password"
    msg.set_content(f"Choose a new password within 30 minutes:\n\n{base}/#reset={token}\n\n"
                    "If you didn't request this change, you can ignore this message.")
    if local:
        local.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(local / f"{uuid4()}.eml", "xb",
                  opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
            stream.write(msg.as_bytes())
        return
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


def issue_reset(email, base, local):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    fingerprint = digest(token)
    with SessionLocal() as db:
        # One email per account per minute, including simultaneous requests.
        count = db.query(User).filter(User.email == email, or_(
            User.reset_expires.is_(None), User.reset_expires <= now + RESET_SECONDS - 60
        )).update({User.reset_digest: fingerprint, User.reset_expires: now + RESET_SECONDS},
                  synchronize_session=False)
        db.commit()
        if count:
            try:
                deliver_reset(email, token, base, local)
            except (OSError, smtplib.SMTPException, ValueError, KeyError):
                db.query(User).filter_by(reset_digest=fingerprint).update(
                    {User.reset_digest: None, User.reset_expires: None}, synchronize_session=False)
                db.commit()
                logging.getLogger(__name__).error("Password reset delivery failed; check mail configuration")


@router.post("/auth/password-reset/request", status_code=202)
def request_reset(data: ResetRequest, tasks: BackgroundTasks):
    base, local = mail_settings()
    tasks.add_task(issue_reset, data.email, base, local)
    return {"delivery": "local" if local else "email"}


@router.post("/auth/password-reset/confirm", status_code=204)
def reset_password(data: NewPassword, db: DB):
    fingerprint = digest(data.token)
    active = db.query(User).filter(User.reset_digest == fingerprint, User.reset_expires > int(time.time()))
    if not active.with_entities(User.id).first():
        raise HTTPException(400, "This reset link has expired or was already used")
    password_hash = hash_password(data.password)
    count = active.filter(User.reset_expires > int(time.time())).update({
        User.password_hash: password_hash, User.session_version: User.session_version + 1,
        User.reset_digest: None, User.reset_expires: None,
    }, synchronize_session=False)
    if count != 1:
        raise HTTPException(400, "This reset link has expired or was already used")
    db.commit()


def guest_for_owner(group, member_id, db, user):
    if group.owner_id != user.id:
        raise HTTPException(403, "Only the owner can invite a guest")
    member = db.query(Member).filter_by(id=member_id, group_id=group.id, user_id=None, active=True).with_for_update().first()
    if not member:
        raise HTTPException(404, "Guest not found")
    return member


@router.post("/groups/{group_id}/members/{member_id}/invite")
def invite_guest(member_id: int, group: Editable, db: DB, user: Account):
    member = guest_for_owner(group, member_id, db, user)
    token = secrets.token_urlsafe(32)
    member.invite_digest = digest(token)
    member.invite_expires = int(time.time()) + INVITE_SECONDS
    db.commit()
    return {"token": token}


@router.delete("/groups/{group_id}/members/{member_id}/invite", status_code=204)
def revoke_invite(member_id: int, group: Editable, db: DB, user: Account):
    member = guest_for_owner(group, member_id, db, user)
    member.invite_digest = member.invite_expires = None
    db.commit()


def invited_guest(db, token):
    return db.query(Member).filter(Member.invite_digest == digest(token),
                                   Member.invite_expires > int(time.time()), Member.active.is_(True), Member.user_id.is_(None))


@router.post("/invitations/preview")
def preview_invite(data: Link, user: Account, db: DB):
    invitation = invited_guest(db, data.token).join(Group).with_entities(Member.name, Group.name).first()
    if not invitation:
        raise HTTPException(410, "This invitation has expired or is no longer available")
    return {"guest": invitation[0], "group": invitation[1]}


@router.post("/invitations/accept")
def accept_invite(data: Link, user: Account, db: DB):
    guest = invited_guest(db, data.token)
    group_id = guest.with_entities(Member.group_id).scalar()
    if group_id is None:
        raise HTTPException(410, "This invitation has expired or is no longer available")
    try:
        count = guest.update({Member.user_id: user.id, Member.invite_digest: None,
                              Member.invite_expires: None}, synchronize_session=False)
        if count != 1:
            raise HTTPException(410, "This invitation has expired or is no longer available")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This account already belongs to the group")
    return {"group_id": group_id}
