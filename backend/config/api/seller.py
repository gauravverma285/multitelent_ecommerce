"""Seller API (Phase 9 marketplace). Served only on tenant hosts, for approved sellers."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from apps.accounts.api import views as auth
from apps.integrations import api as integrations
from apps.marketplace import api as marketplace
from apps.notifications.api import views as notifications

router = SimpleRouter(trailing_slash=False)
router.register("products", marketplace.SellerProductViewSet, basename="product")
router.register("orders", marketplace.SellerOrderViewSet, basename="order")

app_name = "seller"

urlpatterns = [
    path("api/v1/seller/devices", notifications.SellerDevicesView.as_view(), name="devices"),
    path(
        "api/v1/seller/devices/unregister",
        notifications.SellerDeviceUnregisterView.as_view(),
        name="devices-unregister",
    ),
    path(
        "api/v1/seller/notifications",
        notifications.SellerPreferencesView.as_view(),
        name="notification-preferences",
    ),
    path("api/v1/seller/auth/login", auth.SellerLoginView.as_view(), name="auth-login"),
    path("api/v1/seller/auth/refresh", auth.SellerRefreshView.as_view(), name="auth-refresh"),
    path("api/v1/seller/auth/logout", auth.SellerLogoutView.as_view(), name="auth-logout"),
    path(
        "api/v1/seller/auth/logout-all", auth.SellerLogoutAllView.as_view(), name="auth-logout-all"
    ),
    path("api/v1/seller/auth/me", auth.SellerMeView.as_view(), name="auth-me"),
    path(
        "api/v1/seller/auth/password/change",
        auth.SellerPasswordChangeView.as_view(),
        name="auth-password-change",
    ),
    path(
        "api/v1/seller/auth/password/forgot",
        auth.SellerForgotPasswordView.as_view(),
        name="auth-password-forgot",
    ),
    path(
        "api/v1/seller/auth/password/reset",
        auth.SellerResetPasswordView.as_view(),
        name="auth-password-reset",
    ),
    path("api/v1/seller/profile", marketplace.SellerProfileView.as_view(), name="profile"),
    path("api/v1/seller/dashboard", marketplace.SellerDashboardView.as_view(), name="dashboard"),
    path("api/v1/seller/categories", marketplace.SellerCategoriesView.as_view(), name="categories"),
    path(
        "api/v1/seller/category-attributes",
        marketplace.SellerCategoryAttributesView.as_view(),
        name="category-attributes",
    ),
    path("api/v1/seller/media", marketplace.SellerMediaView.as_view(), name="media"),
    path("api/v1/seller/stock", marketplace.SellerStockView.as_view(), name="stock"),
    path("api/v1/seller/earnings", marketplace.SellerEarningsView.as_view(), name="earnings"),
    path(
        "api/v1/seller/integrations/providers",
        integrations.SellerIntegrationProvidersView.as_view(),
        name="integration-providers",
    ),
    path(
        "api/v1/seller/integrations/accounts",
        integrations.SellerIntegrationAccountsView.as_view(),
        name="integration-accounts",
    ),
    path(
        "api/v1/seller/integrations/accounts/<uuid:account_id>",
        integrations.SellerIntegrationAccountView.as_view(),
        name="integration-account",
    ),
    path(
        "api/v1/seller/integrations/accounts/<uuid:account_id>/test",
        integrations.SellerIntegrationAccountTestView.as_view(),
        name="integration-account-test",
    ),
    path(
        "api/v1/seller/integrations/accounts/<uuid:account_id>/calls",
        integrations.SellerIntegrationAccountCallsView.as_view(),
        name="integration-account-calls",
    ),
    path(
        "api/v1/seller/integrations/accounts/<uuid:account_id>/rates",
        integrations.SellerIntegrationAccountRatesView.as_view(),
        name="integration-account-rates",
    ),
    path("api/v1/seller/payouts", marketplace.SellerPayoutsView.as_view(), name="payouts"),
    path(
        "api/v1/seller/payout-details",
        marketplace.SellerPayoutDetailsView.as_view(),
        name="payout-details",
    ),
    path("api/v1/seller/", include(router.urls)),
]
