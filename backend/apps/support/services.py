from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.support.models import Ticket, TicketMessage


class TicketClosed(ValueError):
    pass


def _name(user: User) -> str:
    return user.full_name or user.email


@transaction.atomic
def open_ticket(
    *,
    user: User,
    subject: str,
    body: str,
    category: str = Ticket.Category.GENERAL,
    priority: str = Ticket.Priority.NORMAL,
) -> Ticket:
    """Tenant staff open a ticket (runs in the tenant context)."""
    now = timezone.now()
    ticket = Ticket.objects.create(
        subject=subject,
        category=category,
        priority=priority,
        created_by=user,
        last_message_at=now,
    )
    TicketMessage.objects.create(
        ticket=ticket,
        author_id=user.pk,
        author_name=_name(user),
        side=TicketMessage.Side.TENANT,
        body=body,
    )
    audit.record("support.ticket_opened", actor=user, target=ticket)
    return ticket


@transaction.atomic
def add_message(
    ticket: Ticket, *, user: User, body: str, side: str, is_internal: bool = False
) -> TicketMessage:
    if ticket.status == Ticket.Status.CLOSED:
        raise TicketClosed("This ticket is closed.")
    if side == TicketMessage.Side.TENANT and is_internal:
        raise ValueError("Store users cannot write internal notes.")
    message = TicketMessage.objects.create(
        ticket=ticket,
        tenant_id=ticket.tenant_id,
        author_id=user.pk,
        author_name=_name(user),
        side=side,
        body=body,
        is_internal=is_internal,
    )
    fields = ["last_message_at", "updated_at"]
    ticket.last_message_at = message.created_at
    if not is_internal:
        # A public reply moves the ball to the other side.
        new_status = (
            Ticket.Status.PENDING if side == TicketMessage.Side.PLATFORM else Ticket.Status.OPEN
        )
        if ticket.status != new_status:
            ticket.status = new_status
            fields.append("status")
    ticket.save(update_fields=fields)
    return message
