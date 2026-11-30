"""Tenant admin API. Served only on tenant hosts, for tenant staff."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from apps.accounts.api import views as auth
from apps.audit.api import TenantAuditLogViewSet
from apps.rbac.api import (
    TenantPermissionCatalogViewSet,
    TenantRoleViewSet,
    TenantStaffViewSet,
    TenantTeamViewSet,
)
from apps.support.api.views import TenantTicketViewSet
from apps.tenancy.api import admin as store_admin

router = SimpleRouter(trailing_slash=False)
router.register("support/tickets", TenantTicketViewSet, basename="ticket")
router.register("audit-logs", TenantAuditLogViewSet, basename="audit-log")
router.register("permissions", TenantPermissionCatalogViewSet, basename="permission")
router.register("roles", TenantRoleViewSet, basename="role")
router.register("staff", TenantStaffViewSet, basename="staff")
router.register("teams", TenantTeamViewSet, basename="team")

app_name = "admin"

urlpatterns = [
    path("api/v1/admin/auth/login", auth.StaffLoginView.as_view(), name="auth-login"),
    path("api/v1/admin/auth/refresh", auth.StaffRefreshView.as_view(), name="auth-refresh"),
    path("api/v1/admin/auth/logout", auth.StaffLogoutView.as_view(), name="auth-logout"),
    path("api/v1/admin/auth/logout-all", auth.StaffLogoutAllView.as_view(), name="auth-logout-all"),
    path(
        "api/v1/admin/auth/password/change",
        auth.StaffPasswordChangeView.as_view(),
        name="auth-password-change",
    ),
    path(
        "api/v1/admin/auth/password/forgot",
        auth.StaffForgotPasswordView.as_view(),
        name="auth-password-forgot",
    ),
    path(
        "api/v1/admin/auth/password/reset",
        auth.StaffResetPasswordView.as_view(),
        name="auth-password-reset",
    ),
    path("api/v1/admin/auth/me", auth.StaffMeView.as_view(), name="auth-me"),
    path(
        "api/v1/admin/subscription", store_admin.MySubscriptionView.as_view(), name="subscription"
    ),
    path("api/v1/admin/modules", store_admin.TenantModulesView.as_view(), name="modules"),
    path(
        "api/v1/admin/modules/<slug:code>",
        store_admin.TenantModuleToggleView.as_view(),
        name="module-toggle",
    ),
    path(
        "api/v1/admin/announcements",
        store_admin.TenantAnnouncementsView.as_view(),
        name="announcements",
    ),
    path("api/v1/admin/", include(router.urls)),
]
