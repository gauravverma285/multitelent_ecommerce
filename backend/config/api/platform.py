"""Platform (super admin) API. Served only on the console host."""

from django.urls import path

from apps.accounts.api import views as auth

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
]
