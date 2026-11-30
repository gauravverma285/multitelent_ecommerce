"""Storefront / customer API. Served only on tenant hosts."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from apps.accounts.api import views as auth
from apps.builder.api import NewsletterView, PublicPageView
from apps.catalog import api as catalog
from apps.customers import api as customers
from apps.tenancy.api.views import StoreBootstrapView

router = SimpleRouter(trailing_slash=False)
router.register("account/addresses", customers.AddressViewSet, basename="address")
router.register("account/wishlist", customers.WishlistViewSet, basename="wishlist")

app_name = "store"

urlpatterns = [
    path("api/v1/store/bootstrap", StoreBootstrapView.as_view(), name="bootstrap"),
    path("api/v1/store/pages/<slug:slug>", PublicPageView.as_view(), name="page"),
    path("api/v1/store/newsletter", NewsletterView.as_view(), name="newsletter"),
    path(
        "api/v1/store/catalog/categories",
        catalog.PublicCategoriesView.as_view(),
        name="catalog-categories",
    ),
    path(
        "api/v1/store/catalog/categories/<slug:slug>",
        catalog.PublicCategoryView.as_view(),
        name="catalog-category",
    ),
    path(
        "api/v1/store/catalog/products",
        catalog.PublicProductsView.as_view(),
        name="catalog-products",
    ),
    path(
        "api/v1/store/catalog/products/<slug:slug>",
        catalog.PublicProductView.as_view(),
        name="catalog-product",
    ),
    path("api/v1/store/auth/register", auth.CustomerRegisterView.as_view(), name="auth-register"),
    path("api/v1/store/auth/login", auth.CustomerLoginView.as_view(), name="auth-login"),
    path("api/v1/store/auth/refresh", auth.CustomerRefreshView.as_view(), name="auth-refresh"),
    path("api/v1/store/auth/logout", auth.CustomerLogoutView.as_view(), name="auth-logout"),
    path(
        "api/v1/store/auth/logout-all",
        auth.CustomerLogoutAllView.as_view(),
        name="auth-logout-all",
    ),
    path(
        "api/v1/store/auth/verify-email",
        auth.CustomerVerifyEmailView.as_view(),
        name="auth-verify-email",
    ),
    path(
        "api/v1/store/auth/password/forgot",
        auth.CustomerForgotPasswordView.as_view(),
        name="auth-password-forgot",
    ),
    path(
        "api/v1/store/auth/password/reset",
        auth.CustomerResetPasswordView.as_view(),
        name="auth-password-reset",
    ),
    path(
        "api/v1/store/auth/password/change",
        auth.CustomerPasswordChangeView.as_view(),
        name="auth-password-change",
    ),
    path("api/v1/store/auth/me", auth.CustomerMeView.as_view(), name="auth-me"),
    path("api/v1/store/sitemap", customers.SitemapView.as_view(), name="sitemap"),
    path("api/v1/store/geo/indian-states", customers.IndianStatesView.as_view(), name="states"),
    path("api/v1/store/", include(router.urls)),
]
