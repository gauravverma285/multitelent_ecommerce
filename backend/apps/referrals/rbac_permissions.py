"""Referrals (Phase 14, module ``referrals``)."""

from apps.rbac.registry import tenant_permission

tenant_permission("referrals", "referral", "view", "See referrals, their status and top referrers")
tenant_permission("referrals", "referral", "approve", "Approve or refuse referral rewards")
tenant_permission("referrals", "settings", "manage_settings", "Change the referral rewards")
