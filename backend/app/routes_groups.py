from dataclasses import asdict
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
    group = (db.query(Group).filter(Group.id == group_id)
             .with_for_update(read=not write, of=Group).first())
    if group is None or not db.query(Member.id).filter_by(group_id=group_id, user_id=user.id, active=True).first():
        raise HTTPException(404, "Group not found")
    return group


def read_group(group_id: int, db: DB, user: Account):
    return group_access(group_id, db, user)


def write_group(group_id: int, db: DB, user: Account):
    return group_access(group_id, db, user, write=True)


Editable = Annotated[Group, Depends(write_group)]


def group_info(group):
    return {"id": group.id, "name": group.name, "currency": group.currency, "owner_id": group.owner_id, "archived": group.archived}


def group_rows(db, model, group_id):
    return db.query(model).filter(model.group_id == group_id).order_by(model.id).all()


def ledger_data(db, group):
    members = group_rows(db, Member, group.id)
    expenses = db.query(Expense).filter_by(group_id=group.id, deleted=False).order_by(Expense.id).all()
    payments = group_rows(db, Payment, group.id)
    shares = (db.query(Share).join(Expense).filter(Expense.group_id == group.id, Expense.deleted.is_(False))
              .order_by(Share.expense_id, Share.member_id).all())
    totals = ledger.balances([m.id for m in members], expenses, shares, payments)
    return members, expenses, payments, shares, totals


@router.get("")
def groups(db: DB, user: Account, include_archived: bool = False):
    rows = db.query(Group).join(Member).filter(Member.user_id == user.id, Member.active.is_(True)).order_by(Group.id)
    if not include_archived:
        rows = rows.filter(Group.archived.is_(False))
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
    members, expenses, payments, shares, totals = ledger_data(db, group)
    deleted = (db.query(Expense.id, Expense.description, Expense.amount_cents, Expense.date)
               .filter_by(group_id=group.id, deleted=True).order_by(Expense.id.desc()))
    net = {member: balance.net for member, balance in totals.items()}
    splits = {e.id: [] for e in expenses}
    for s in shares:
        splits[s.expense_id].append(dict(member_id=s.member_id, cents=s.cents))
    return {
        **group_info(group),
        "members": [dict(id=m.id, name=m.name, user_id=m.user_id, active=m.active, balance_cents=net[m.id],
                         breakdown_cents=asdict(totals[m.id])) for m in members],
        "deleted_expenses": [row._asdict() for row in deleted],
        "expenses": [dict(id=e.id, description=e.description, date=e.date, amount_cents=e.amount_cents,
                          payer_id=e.payer_id, split_mode=e.split_mode, shares=splits[e.id]) for e in expenses],
        "payments": [dict(id=p.id, sender_id=p.sender_id, recipient_id=p.recipient_id,
                          amount_cents=p.amount_cents, date=p.date) for p in payments],
        "suggestions": ledger.suggestions(net),
    }


def require_owner(group, user):
    if group.owner_id != user.id:
        raise HTTPException(403, "Only the group owner can manage this trip")


@router.put("/{group_id}/archive")
def archive_group(data: schemas.GroupArchive, group: Editable, db: DB, user: Account):
    require_owner(group, user)
    group.archived = data.archived
    db.commit()
    return group_info(group)


@router.delete("/{group_id}", status_code=204)
def delete_group(group: Editable, db: DB, user: Account):
    require_owner(group, user)
    expenses = db.query(Expense.id).filter_by(group_id=group.id)
    db.query(Share).filter(Share.expense_id.in_(expenses)).delete(synchronize_session=False)
    for model in (Payment, Expense, Member):
        db.query(model).filter_by(group_id=group.id).delete(synchronize_session=False)
    db.delete(group)
    db.commit()


@router.delete("/{group_id}/members/{member_id}", status_code=204)
def remove_member(member_id: int, group: Editable, db: DB, user: Account):
    require_owner(group, user)
    member = entry(db, Member, group, member_id)
    if member.user_id == group.owner_id:
        raise HTTPException(409, "The trip owner must remain a member")
    member.active = False
    member.invite_digest = member.invite_expires = None
    db.commit()


@router.post("/{group_id}/members", status_code=201)
def add_member(data: schemas.MemberCreate, group: Editable, db: DB, user: Account):
    require_owner(group, user)
    if bool(data.name) == bool(data.email):
        raise HTTPException(422, "Enter either a guest name or a registered email")
    account = None
    if data.email:
        account = db.query(User).filter_by(email=data.email).first()
        if account is None:
            raise HTTPException(404, "Ask this friend to create an account first")
    former = db.query(Member).filter_by(group_id=group.id, active=False)
    if account:
        member = former.filter_by(user_id=account.id).first()
    else:
        member = former.filter_by(user_id=None, name=data.name).first()
    if member is None:
        member = Member(group_id=group.id, name=account.name if account else data.name,
                        user_id=account.id if account else None)
    member.active = True
    db.add(member)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That account or name is already in the group")
    return {"id": member.id}


def save_expense(db, group, data, expense):
    members = {m.id for m in group_rows(db, Member, group.id) if m.active}
    if data.payer_id not in members and data.payer_id != expense.payer_id:
        raise HTTPException(422, "Choose a payer from this group")
    # A correction may retain former participants already on this bill.
    if expense.id is not None:
        members.update(row.member_id for row in db.query(Share.member_id).filter_by(expense_id=expense.id))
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
    expense = entry(db, Expense, group, entry_id)
    if expense.deleted:
        raise HTTPException(409, "Restore this expense before editing it")
    return save_expense(db, group, data, expense)


@router.delete("/{group_id}/expenses/{entry_id}", status_code=204)
def remove_expense(entry_id: int, group: Editable, db: DB):
    expense = entry(db, Expense, group, entry_id)
    expense.deleted = True
    db.commit()


@router.put("/{group_id}/expenses/{entry_id}/restore", status_code=204)
def restore_expense(entry_id: int, group: Editable, db: DB):
    expense = entry(db, Expense, group, entry_id)
    expense.deleted = False
    db.commit()


@router.post("/{group_id}/payments", status_code=201)
def record_payment(data: schemas.PaymentInput, group: Editable, db: DB, key: RequestKey = None):
    existing = prior_entry(db, Payment, group, key)
    if existing:
        return {"id": existing.id}
    *_, totals = ledger_data(db, group)
    if data.sender_id not in totals or data.recipient_id not in totals:
        raise HTTPException(422, "Choose people from this group")
    maximum = min(-totals[data.sender_id].net, totals[data.recipient_id].net)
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
