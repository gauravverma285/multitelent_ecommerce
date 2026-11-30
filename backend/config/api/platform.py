"""Platform (super admin) API. Served only on the console host."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from apps.accounts.api import mfa_views
from apps.accounts.api import views as auth
from apps.audit.api import PlatformAuditLogViewSet
from apps.builder import api as builder
from apps.platform_ops.api.platform import AnalyticsViewSet, AnnouncementViewSet, SettingsView
from apps.rbac.api import (
    PlatformPermissionCatalogViewSet,
    PlatformRoleViewSet,
    PlatformStaffViewSet,
)
from apps.subscriptions.api.platform import ModuleCatalogViewSet, PlanViewSet
from apps.support.api.views import PlatformTicketViewSet
from apps.tenancy.api.platform import TenantViewSet

router = SimpleRouter(trailing_slash=False)
router.register("tenants", TenantViewSet, basename="tenant")
router.register("plans", PlanViewSet, basename="plan")
router.register("modules", ModuleCatalogViewSet, basename="module")
router.register("announcements", AnnouncementViewSet, basename="announcement")
router.register("support/tickets", PlatformTicketViewSet, basename="ticket")
router.register("audit-logs", PlatformAuditLogViewSet, basename="audit-log")
router.register("analytics", AnalyticsViewSet, basename="analytics")
router.register("permissions", PlatformPermissionCatalogViewSet, basename="permission")
router.register("roles", PlatformRoleViewSet, basename="role")
router.register("staff", PlatformStaffViewSet, basename="staff")
router.register("templates", builder.PlatformTemplateViewSet, basename="template")

app_name = "platform"

urlpatterns = [
    path("api/v1/platform/auth/login", auth.PlatformLoginView.as_view(), name="auth-login"),
    path("api/v1/platform/auth/refresh", auth.PlatformRefreshView.as_view(), name="auth-refresh"),
    path("api/v1/platform/auth/logout", auth.PlatformLogoutView.as_view(), name="auth-logout"),
    path(
        "api/v1/platform/auth/logout-all",
        auth.PlatformLogoutAllView.as_view(),
        name="auth-logout-all",
    ),
    path(
        "api/v1/platform/auth/password/change",
        auth.PlatformPasswordChangeView.as_view(),
        name="auth-password-change",
    ),
    path("api/v1/platform/auth/me", auth.PlatformMeView.as_view(), name="auth-me"),
    path(
        "api/v1/platform/auth/password/forgot",
        auth.PlatformForgotPasswordView.as_view(),
        name="auth-password-forgot",
    ),
    path(
        "api/v1/platform/auth/password/reset",
        auth.PlatformResetPasswordView.as_view(),
        name="auth-password-reset",
    ),
    path("api/v1/platform/auth/mfa/verify", mfa_views.MfaVerifyView.as_view(), name="mfa-verify"),
    path(
        "api/v1/platform/auth/mfa/enroll/start",
        mfa_views.MfaEnrollStartView.as_view(),
        name="mfa-enroll-start",
    ),
    path(
        "api/v1/platform/auth/mfa/enroll/confirm",
        mfa_views.MfaEnrollConfirmView.as_view(),
        name="mfa-enroll-confirm",
    ),
    path(
        "api/v1/platform/auth/mfa/disable", mfa_views.MfaDisableView.as_view(), name="mfa-disable"
    ),
    path("api/v1/platform/settings", SettingsView.as_view(), name="settings"),
    path(
        "api/v1/platform/section-types",
        builder.PlatformSectionTypesView.as_view(),
        name="section-types",
    ),
    path(
        "api/v1/platform/section-types/<slug:type_>",
        builder.PlatformSectionTypeToggleView.as_view(),
        name="section-type-toggle",
    ),
    path("api/v1/platform/", include(router.urls)),
]
