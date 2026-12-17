"""WhatsApp order updates (Phase 13, module ``whatsapp``)."""

from apps.rbac.registry import tenant_permission

tenant_permission(
    "whatsapp",
    "message",
    "view",
    "See the WhatsApp messages sent to customers and their delivery status",
)
