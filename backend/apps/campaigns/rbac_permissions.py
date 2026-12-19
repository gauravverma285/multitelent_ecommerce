"""Marketing audience and campaigns (Phase 14, module ``campaigns``)."""

from apps.rbac.registry import tenant_permission

tenant_permission("campaigns", "audience", "view", "See marketing consent and segments")
tenant_permission("campaigns", "audience", "export", "Download the emails that opted in to offers")
tenant_permission("campaigns", "segment", "edit", "Create, change and delete segments")
tenant_permission("campaigns", "campaign", "view", "See email campaigns and their reports")
tenant_permission("campaigns", "campaign", "edit", "Create and change email campaigns")
tenant_permission("campaigns", "campaign", "publish", "Send, schedule, pause and cancel campaigns")
tenant_permission("campaigns", "settings", "manage_settings", "Change the campaign sending limit")
