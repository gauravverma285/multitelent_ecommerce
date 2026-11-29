"""Tenant admin API. Served only on tenant hosts, for tenant staff."""

from django.urls import path

from apps.accounts.api import views as auth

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
    path("api/v1/admin/auth/me", auth.StaffMeView.as_view(), name="auth-me"),
]
