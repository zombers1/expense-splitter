from sqlalchemy import BigInteger, Boolean, Column, Index, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, false, func, true
from app.db import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True, index=True, nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    __table_args__ = (Index("ix_users_reset", "reset_digest", unique=True),)
    session_version = Column(Integer, nullable=False, server_default="0")
    reset_digest = Column(String(64))
    reset_expires = Column(BigInteger)
    password_hash = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)



class Group(Base):
    __tablename__ = "groups"
    archived = Column(Boolean, nullable=False, server_default=false())
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    currency = Column(String(3), nullable=False)
    owner_id = Column(ForeignKey("users.id"), nullable=False)


class Member(Base):
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("group_id", "user_id"), UniqueConstraint("group_id", "name"),
                      Index("ix_members_invite", "invite_digest", unique=True))
    active = Column(Boolean, nullable=False, server_default=true())
    invite_digest = Column(String(64))
    invite_expires = Column(BigInteger)
    id = Column(Integer, primary_key=True)
    group_id = Column(ForeignKey("groups.id"), nullable=False, index=True)
    user_id = Column(ForeignKey("users.id"))
    name = Column(String(120), nullable=False)


class Expense(Base):
    __tablename__ = "expenses"
    deleted = Column(Boolean, nullable=False, server_default=false())
    __table_args__ = (UniqueConstraint("group_id", "request_key"),)
    request_key = Column(String(36))
    id = Column(Integer, primary_key=True)
    group_id = Column(ForeignKey("groups.id"), nullable=False, index=True)
    description = Column(String(120), nullable=False)
    date = Column(Date, nullable=False)
    amount_cents = Column(Integer, nullable=False)
    payer_id = Column(ForeignKey("members.id"), nullable=False)
    split_mode = Column(String(8), nullable=False)


class Share(Base):
    __tablename__ = "shares"
    expense_id = Column(ForeignKey("expenses.id"), primary_key=True)
    member_id = Column(ForeignKey("members.id"), primary_key=True)
    cents = Column(Integer, nullable=False)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("group_id", "request_key"),)
    request_key = Column(String(36))
    id = Column(Integer, primary_key=True)
    group_id = Column(ForeignKey("groups.id"), nullable=False, index=True)
    sender_id = Column(ForeignKey("members.id"), nullable=False)
    recipient_id = Column(ForeignKey("members.id"), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    date = Column(Date, nullable=False)
