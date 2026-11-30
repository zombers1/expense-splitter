from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import ledger, schemas
from app.db import get_db
from app.models import Expense, Group, Member, Payment, Share, User
from app.security import get_current_user

router = APIRouter(prefix="/groups", tags=["groups"])
DB = Annotated[Session, Depends(get_db)]
Account = Annotated[User, Depends(get_current_user)]


def group_access(group_id: int, db: DB, user: Account, write=False):
    # Hold a consistent view across ledger reads and serialize writes per group.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE" if write else "BEGIN"))
    group = (db.query(Group).join(Member)
             .filter(Group.id == group_id, Member.user_id == user.id)
             .with_for_update(read=not write, of=Group).first())
    if group is None:
        raise HTTPException(404, "Group not found")
    return group


def read_group(group_id: int, db: DB, user: Account):
    return group_access(group_id, db, user)


def write_group(group_id: int, db: DB, user: Account):
    return group_access(group_id, db, user, write=True)


Editable = Annotated[Group, Depends(write_group)]


def group_info(group):
    return {"id": group.id, "name": group.name, "currency": group.currency, "owner_id": group.owner_id}


def group_rows(db, model, group_id):
    return db.query(model).filter(model.group_id == group_id).order_by(model.id).all()


def ledger_data(db, group):
    members = group_rows(db, Member, group.id)
    expenses = group_rows(db, Expense, group.id)
    payments = group_rows(db, Payment, group.id)
    shares = (db.query(Share).join(Expense).filter(Expense.group_id == group.id)
              .order_by(Share.expense_id, Share.member_id).all())
    net = ledger.balances([m.id for m in members], expenses, shares, payments)
    return members, expenses, payments, shares, net


@router.get("")
def groups(db: DB, user: Account):
    rows = db.query(Group).join(Member).filter(Member.user_id == user.id).order_by(Group.id)
    return [group_info(g) for g in rows]


@router.post("", status_code=201)
def create_group(data: schemas.GroupCreate, db: DB, user: Account):
    group = Group(**data.model_dump(), owner_id=user.id)
    db.add(group)
    db.flush()
    db.add(Member(group_id=group.id, name=user.name, user_id=user.id))
    db.commit()
    return group_info(group)


@router.get("/{group_id}")
def detail(group: Annotated[Group, Depends(read_group)], db: DB):
    members, expenses, payments, shares, net = ledger_data(db, group)
    splits = {e.id: [] for e in expenses}
    for s in shares:
        splits[s.expense_id].append(dict(member_id=s.member_id, cents=s.cents))
    return {
        **group_info(group),
        "members": [dict(id=m.id, name=m.name, user_id=m.user_id, balance_cents=net[m.id]) for m in members],
        "expenses": [dict(id=e.id, description=e.description, date=e.date, amount_cents=e.amount_cents,
                          payer_id=e.payer_id, split_mode=e.split_mode, shares=splits[e.id]) for e in expenses],
        "payments": [dict(id=p.id, sender_id=p.sender_id, recipient_id=p.recipient_id,
                          amount_cents=p.amount_cents, date=p.date) for p in payments],
        "suggestions": ledger.suggestions(net),
    }


@router.post("/{group_id}/members", status_code=201)
def add_member(data: schemas.MemberCreate, group: Editable, db: DB, user: Account):
    if user.id != group.owner_id:
        raise HTTPException(403, "Only the group owner can add people")
    if bool(data.name) == bool(data.email):
        raise HTTPException(422, "Enter either a guest name or a registered email")
    account = None
    if data.email:
        account = db.query(User).filter_by(email=data.email).first()
        if account is None:
            raise HTTPException(404, "Ask this friend to create an account first")
    member = Member(group_id=group.id, name=account.name if account else data.name,
                    user_id=account.id if account else None)
    db.add(member)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That account or name is already in the group")
    return {"id": member.id}


def save_expense(db, group, data, expense):
    members = {m.id for m in group_rows(db, Member, group.id)}
    if data.payer_id not in members:
        raise HTTPException(422, "Choose a payer from this group")
    try:
        mode, amounts = ledger.allocate(data.amount_cents, data.shares, members)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    expense.description = data.description
    expense.date = data.date
    expense.amount_cents = data.amount_cents
    expense.payer_id = data.payer_id
    expense.split_mode = mode
    db.add(expense)
    db.flush()
    db.query(Share).filter_by(expense_id=expense.id).delete()
    db.add_all(Share(expense_id=expense.id, member_id=m, cents=c) for m, c in amounts.items())
    db.commit()
    return {"id": expense.id}


def entry(db, model, group, entry_id):
    row = db.query(model).filter_by(group_id=group.id, id=entry_id).first()
    if row is None:
        raise HTTPException(404, "Entry not found")
    return row


RequestKey = Annotated[UUID | None, Header(alias="Idempotency-Key")]


def prior_entry(db, model, group, key):
    if key is not None:
        return db.query(model).filter_by(group_id=group.id, request_key=str(key)).first()
    return None


@router.post("/{group_id}/expenses", status_code=201)
def add_expense(data: schemas.ExpenseInput, group: Editable, db: DB, key: RequestKey = None):
    existing = prior_entry(db, Expense, group, key)
    if existing:
        return {"id": existing.id}
    expense = Expense(group_id=group.id, request_key=str(key) if key else None)
    return save_expense(db, group, data, expense)


@router.put("/{group_id}/expenses/{entry_id}")
def update_expense(entry_id: int, data: schemas.ExpenseInput, group: Editable, db: DB):
    return save_expense(db, group, data, entry(db, Expense, group, entry_id))


@router.delete("/{group_id}/expenses/{entry_id}", status_code=204)
def remove_expense(entry_id: int, group: Editable, db: DB):
    expense = entry(db, Expense, group, entry_id)
    db.query(Share).filter_by(expense_id=expense.id).delete()
    db.delete(expense)
    db.commit()


@router.post("/{group_id}/payments", status_code=201)
def record_payment(data: schemas.PaymentInput, group: Editable, db: DB, key: RequestKey = None):
    existing = prior_entry(db, Payment, group, key)
    if existing:
        return {"id": existing.id}
    *_, net = ledger_data(db, group)
    maximum = min(-net.get(data.sender_id, 0), net.get(data.recipient_id, 0))
    if data.amount_cents > maximum:
        raise HTTPException(409, "Payment exceeds the current outstanding balance")
    payment = Payment(group_id=group.id, date=date.today(), request_key=str(key) if key else None, **data.model_dump())
    db.add(payment)
    db.commit()
    return {"id": payment.id}


@router.delete("/{group_id}/payments/{entry_id}", status_code=204)
def remove_payment(entry_id: int, group: Editable, db: DB):
    db.delete(entry(db, Payment, group, entry_id))
    db.commit()
