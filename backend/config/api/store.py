"""Storefront / customer API. Served only on tenant hosts."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from apps.accounts.api import views as auth
from apps.builder.api import NewsletterView, PublicPageView
from apps.campaigns import api as campaigns
from apps.catalog import api as catalog
from apps.customers import api as customers
from apps.gift_cards import api as gift_cards
from apps.loyalty import api as loyalty
from apps.marketplace import api as marketplace
from apps.notifications.api import views as notifications
from apps.orders import api as orders
from apps.orders import courier_api
from apps.policies.api import PublicPolicyView
from apps.promotions import api as promotions
from apps.referrals import api as referrals
from apps.tenancy.api.views import StoreBootstrapView
from apps.whatsapp import api as whatsapp

router = SimpleRouter(trailing_slash=False)
router.register("account/addresses", customers.AddressViewSet, basename="address")
router.register("account/wishlist", customers.WishlistViewSet, basename="wishlist")
router.register("account/orders", orders.CustomerOrderViewSet, basename="order")
router.register("guest-orders", orders.GuestOrderViewSet, basename="guest-order")

app_name = "store"

urlpatterns = [
    path(
        "api/v1/store/account/recently-viewed",
        customers.RecentlyViewedView.as_view(),
        name="recently-viewed",
    ),
    path(
        "api/v1/store/account/devices", notifications.CustomerDevicesView.as_view(), name="devices"
    ),
    path(
        "api/v1/store/account/devices/unregister",
        notifications.CustomerDeviceUnregisterView.as_view(),
        name="devices-unregister",
    ),
    path(
        "api/v1/store/account/notifications",
        notifications.CustomerPreferencesView.as_view(),
        name="notification-preferences",
    ),
    path("api/v1/store/bootstrap", StoreBootstrapView.as_view(), name="bootstrap"),
    path("api/v1/store/pages/<slug:slug>", PublicPageView.as_view(), name="page"),
    path("api/v1/store/policies/<str:kind>", PublicPolicyView.as_view(), name="policy"),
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
    path("api/v1/store/compare", catalog.CompareView.as_view(), name="store-compare"),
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
    path(
        "api/v1/store/account/delete",
        auth.CustomerAccountDeleteView.as_view(),
        name="account-delete",
    ),
    path("api/v1/store/sitemap", customers.SitemapView.as_view(), name="sitemap"),
    path("api/v1/store/cart", orders.CartView.as_view(), name="cart"),
    path("api/v1/store/marketplace", marketplace.MarketplaceInfoView.as_view(), name="marketplace"),
    path(
        "api/v1/store/razorpayx-webhook",
        marketplace.RazorpayXWebhookView.as_view(),
        name="razorpayx-webhook",
    ),
    path("api/v1/store/sellers/apply", marketplace.SellerApplyView.as_view(), name="seller-apply"),
    path("api/v1/store/sellers/<slug:slug>", marketplace.PublicSellerView.as_view(), name="seller"),
    path(
        "api/v1/store/account/seller-reviews",
        marketplace.CustomerSellerReviewView.as_view(),
        name="seller-review",
    ),
    path("api/v1/store/cart/lines", orders.CartLinesView.as_view(), name="cart-lines"),
    path("api/v1/store/cart/coupon", orders.CartCouponView.as_view(), name="cart-coupon"),
    path("api/v1/store/cart/points", orders.CartPointsView.as_view(), name="cart-points"),
    path(
        "api/v1/store/cart/gift-cards", orders.CartGiftCardsView.as_view(), name="cart-gift-cards"
    ),
    path(
        "api/v1/store/cart/gift-cards/<uuid:card_id>",
        orders.CartGiftCardView.as_view(),
        name="cart-gift-card",
    ),
    path(
        "api/v1/store/marketing/unsubscribe",
        promotions.UnsubscribeView.as_view(),
        name="marketing-unsubscribe",
    ),
    path("api/v1/store/cart/lines/<uuid:line_id>", orders.CartLineView.as_view(), name="cart-line"),
    path("api/v1/store/checkout", orders.CheckoutView.as_view(), name="checkout"),
    path("api/v1/store/checkout/guest", orders.GuestCheckoutView.as_view(), name="checkout-guest"),
    path(
        "api/v1/store/checkout/options",
        orders.CheckoutOptionsView.as_view(),
        name="checkout-options",
    ),
    path(
        "api/v1/store/payments/razorpay/webhook",
        orders.RazorpayWebhookView.as_view(),
        name="razorpay-webhook",
    ),
    path(
        "api/v1/store/catalog/products/<slug:slug>/reviews",
        orders.ProductReviewsView.as_view(),
        name="product-reviews",
    ),
    path("api/v1/store/geo/indian-states", customers.IndianStatesView.as_view(), name="states"),
    path(
        "api/v1/store/courier-updates",
        courier_api.CourierUpdatesView.as_view(),
        name="courier-updates",
    ),
    path(
        "api/v1/store/whatsapp-webhook",
        whatsapp.WhatsAppWebhookView.as_view(),
        name="whatsapp-webhook",
    ),
    path(
        "api/v1/store/loyalty",
        loyalty.StoreLoyaltyView.as_view(),
        name="store-loyalty",
    ),
    path("api/v1/store/campaigns/open", campaigns.CampaignOpenView.as_view(), name="campaign-open"),
    path(
        "api/v1/store/campaigns/click",
        campaigns.CampaignClickView.as_view(),
        name="campaign-click",
    ),
    path(
        "api/v1/store/marketing/one-click",
        campaigns.OneClickUnsubscribeView.as_view(),
        name="marketing-one-click",
    ),
    path(
        "api/v1/store/account/marketing",
        campaigns.CustomerMarketingView.as_view(),
        name="account-marketing",
    ),
    path(
        "api/v1/store/referrals",
        referrals.StoreReferralsView.as_view(),
        name="store-referrals",
    ),
    path(
        "api/v1/store/referrals/codes/<str:code>",
        referrals.StoreReferralCodeView.as_view(),
        name="store-referral-code",
    ),
    path(
        "api/v1/store/gift-cards/balance",
        gift_cards.StoreGiftCardBalanceView.as_view(),
        name="store-gift-card-balance",
    ),
    path(
        "api/v1/store/gift-cards",
        gift_cards.StoreGiftCardShopView.as_view(),
        name="store-gift-card-shop",
    ),
    path(
        "api/v1/store/gift-cards/purchase",
        gift_cards.StoreGiftCardPurchaseView.as_view(),
        name="store-gift-card-purchase",
    ),
    path(
        "api/v1/store/account/whatsapp",
        whatsapp.CustomerWhatsAppView.as_view(),
        name="account-whatsapp",
    ),
    path("api/v1/store/", include(router.urls)),
]
