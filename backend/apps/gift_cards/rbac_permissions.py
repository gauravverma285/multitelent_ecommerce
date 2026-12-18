"""Gift cards (Phase 14, module ``gift_cards``)."""

from apps.rbac.registry import tenant_permission

tenant_permission("gift_cards", "card", "view", "See gift cards, their balances and history")
tenant_permission("gift_cards", "card", "create", "Issue gift cards and resend their emails")
tenant_permission(
    "gift_cards", "card", "edit", "Disable or enable gift cards and adjust their balance"
)
tenant_permission("gift_cards", "settings", "manage_settings", "Change the gift card rules")
