from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Cents = Annotated[int, Field(strict=True, gt=0, le=999_999_999)]


class UserCreate(BaseModel):
    name: Name
    email: Annotated[EmailStr, Field(max_length=255)]
    password: Annotated[str, Field(min_length=8, max_length=256)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    email: EmailStr


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class GroupCreate(BaseModel):
    name: Name
    currency: Literal["USD", "EUR", "GBP", "CAD", "AUD"] = "USD"


class GroupArchive(BaseModel):
    archived: bool


class MemberCreate(BaseModel):
    name: Name | None = None
    email: EmailStr | None = None


class ShareInput(BaseModel):
    member_id: int
    cents: Cents | None = None


class ExpenseInput(BaseModel):
    description: Name
    date: date
    amount_cents: Cents
    payer_id: int
    shares: Annotated[list[ShareInput], Field(min_length=1)]


class PaymentInput(BaseModel):
    sender_id: int
    recipient_id: int
    amount_cents: Cents
