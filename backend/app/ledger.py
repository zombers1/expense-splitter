"""Group arithmetic. All amounts are integer minor units of the group's currency."""


from dataclasses import dataclass


def allocate(total, shares, members):
    participants = sorted(s.member_id for s in shares)
    if len(set(participants)) != len(shares) or not set(participants) <= members:
        raise ValueError("Choose distinct participants from this group")
    if all(s.cents is None for s in shares):
        each, remainder = divmod(total, len(shares))
        return "equal", {member: each + (i < remainder) for i, member in enumerate(participants)}
    if any(s.cents is None for s in shares) or sum(s.cents for s in shares) != total:
        raise ValueError("Custom shares must add up to the expense total")
    return "exact", {s.member_id: s.cents for s in shares}


@dataclass
class Balance:
    bills_paid: int = 0
    shares_owed: int = 0
    payments_sent: int = 0
    payments_received: int = 0

    @property
    def net(self):
        return self.bills_paid - self.shares_owed + self.payments_sent - self.payments_received


def balances(members, expenses, shares, payments):
    totals = {member: Balance() for member in members}
    for expense in expenses:
        totals[expense.payer_id].bills_paid += expense.amount_cents
    for share in shares:
        totals[share.member_id].shares_owed += share.cents
    for payment in payments:
        totals[payment.sender_id].payments_sent += payment.amount_cents
        totals[payment.recipient_id].payments_received += payment.amount_cents
    return totals


def suggestions(net):
    creditors = sorted(((-v, m) for m, v in net.items() if v > 0))
    debtors = sorted((v, m) for m, v in net.items() if v < 0)
    transfers = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        owed, sender = debtors[i]
        credit, recipient = creditors[j]
        amount = min(-owed, -credit)
        transfers.append(dict(sender_id=sender, recipient_id=recipient, amount_cents=amount))
        debtors[i] = (owed + amount, sender)
        creditors[j] = (credit + amount, recipient)
        i += owed + amount == 0
        j += credit + amount == 0
    return transfers
