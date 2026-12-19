"""Tenant admin API. Served only on tenant hosts, for tenant staff."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from apps.accounts.api import views as auth
from apps.ai import api as ai
from apps.analytics import api as analytics
from apps.audit.api import TenantAuditLogViewSet
from apps.builder import api as builder
from apps.campaigns import api as campaigns
from apps.catalog import api as catalog
from apps.gift_cards import api as gift_cards
from apps.integrations import api as integrations
from apps.inventory import api as inventory
from apps.loyalty import api as loyalty
from apps.marketplace import api as marketplace
from apps.notifications.api import views as notifications
from apps.orders import api as orders
from apps.orders import courier_api
from apps.payments import api as payments_api
from apps.policies import api as policies
from apps.pos import api as pos
from apps.promotions import api as promotions
from apps.public_api import api as public_api
from apps.rbac.api import (
    TenantPermissionCatalogViewSet,
    TenantRoleViewSet,
    TenantStaffViewSet,
    TenantTeamViewSet,
)
from apps.referrals import api as referrals
from apps.support.api.views import TenantTicketViewSet
from apps.tax import api as tax
from apps.tenancy.api import admin as store_admin
from apps.webhooks import api as webhooks
from apps.whatsapp import api as whatsapp

router = SimpleRouter(trailing_slash=False)
router.register("support/tickets", TenantTicketViewSet, basename="ticket")
router.register("audit-logs", TenantAuditLogViewSet, basename="audit-log")
router.register("permissions", TenantPermissionCatalogViewSet, basename="permission")
router.register("roles", TenantRoleViewSet, basename="role")
router.register("staff", TenantStaffViewSet, basename="staff")
router.register("teams", TenantTeamViewSet, basename="team")
router.register("builder/pages", builder.PageViewSet, basename="builder-page")
router.register("builder/media", builder.MediaViewSet, basename="builder-media")
router.register("builder/templates", builder.StoreTemplateViewSet, basename="builder-template")
router.register("builder/subscribers", builder.SubscriberViewSet, basename="builder-subscriber")
router.register("catalog/categories", catalog.CategoryViewSet, basename="catalog-category")
router.register("catalog/attributes", catalog.AttributeViewSet, basename="catalog-attribute")
router.register("catalog/documents", catalog.DocumentViewSet, basename="catalog-document")
router.register("catalog/imports", catalog.ProductImportViewSet, basename="catalog-import")
router.register("catalog/products", catalog.ProductViewSet, basename="catalog-product")
router.register("inventory/locations", inventory.LocationViewSet, basename="inventory-location")
router.register("inventory/stock", inventory.StockViewSet, basename="inventory-stock")
router.register("inventory/counts", inventory.CountViewSet, basename="inventory-count")
router.register(
    "inventory/count-sheets", inventory.CountSheetViewSet, basename="inventory-count-sheet"
)
router.register("inventory/transfers", inventory.TransferViewSet, basename="inventory-transfer")
router.register("inventory/suppliers", inventory.SupplierViewSet, basename="inventory-supplier")
router.register(
    "inventory/purchase-orders", inventory.PurchaseOrderViewSet, basename="inventory-po"
)
router.register("inventory/movements", inventory.MovementViewSet, basename="inventory-movement")
router.register("orders", orders.AdminOrderViewSet, basename="order")
router.register("returns", orders.AdminReturnViewSet, basename="return")
router.register("reviews", orders.AdminReviewViewSet, basename="review")
router.register("marketplace/sellers", marketplace.AdminSellerViewSet, basename="mp-seller")
router.register(
    "marketplace/product-approvals", marketplace.AdminProductApprovalViewSet, basename="mp-product"
)
router.register(
    "marketplace/commission-rules", marketplace.AdminCommissionRuleViewSet, basename="mp-rule"
)
router.register("marketplace/payouts", marketplace.AdminPayoutViewSet, basename="mp-payout")
router.register(
    "marketplace/seller-orders", marketplace.AdminSellerOrderViewSet, basename="mp-order"
)
router.register("settings/shipping-zones", marketplace.ShippingZoneViewSet, basename="zone")
router.register("marketing/coupons", promotions.CouponViewSet, basename="coupon")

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
    path("api/v1/admin/builder/schema", builder.SectionSchemaView.as_view(), name="builder-schema"),
    path("api/v1/admin/builder/theme", builder.ThemeView.as_view(), name="builder-theme"),
    path(
        "api/v1/admin/builder/theme/publish",
        builder.ThemePublishView.as_view(),
        name="builder-theme-publish",
    ),
    path(
        "api/v1/admin/inventory/settings",
        inventory.StockSettingsView.as_view(),
        name="inventory-settings",
    ),
    path(
        "api/v1/admin/inventory/reports/low-stock",
        inventory.LowStockView.as_view(),
        name="inventory-low-stock",
    ),
    path(
        "api/v1/admin/inventory/reports/valuation",
        inventory.ValuationView.as_view(),
        name="inventory-valuation",
    ),
    path(
        "api/v1/admin/payments/settlements",
        payments_api.SettlementReportView.as_view(),
        name="settlements",
    ),
    path(
        "api/v1/admin/payments/settlements/export",
        payments_api.SettlementExportView.as_view(),
        name="settlements-export",
    ),
    path(
        "api/v1/admin/payments/settlements/fetch",
        payments_api.SettlementFetchView.as_view(),
        name="settlements-fetch",
    ),
    path(
        "api/v1/admin/payments/settlements/settings",
        payments_api.ReconSettingsView.as_view(),
        name="settlements-settings",
    ),
    path(
        "api/v1/admin/settings/payments",
        orders.PaymentSettingsView.as_view(),
        name="payment-settings",
    ),
    path(
        "api/v1/admin/settings/email",
        notifications.EmailSettingsView.as_view(),
        name="email-settings",
    ),
    path(
        "api/v1/admin/settings/email/test",
        notifications.EmailSettingsTestView.as_view(),
        name="email-settings-test",
    ),
    path("api/v1/admin/settings/tax", tax.TaxSettingsView.as_view(), name="tax-settings"),
    path("api/v1/admin/policies", policies.PolicyListView.as_view(), name="policies"),
    path("api/v1/admin/policies/<str:kind>", policies.PolicyDetailView.as_view(), name="policy"),
    path(
        "api/v1/admin/policies/<str:kind>/publish",
        policies.PolicyPublishView.as_view(),
        name="policy-publish",
    ),
    path(
        "api/v1/admin/policies/<str:kind>/template",
        policies.PolicyTemplateView.as_view(),
        name="policy-template",
    ),
    path(
        "api/v1/admin/tax/missing-products",
        tax.MissingTaxDataView.as_view(),
        name="tax-missing-products",
    ),
    path(
        "api/v1/admin/settings/checkout",
        orders.CheckoutSettingsView.as_view(),
        name="checkout-settings",
    ),
    path("api/v1/admin/ai/status", ai.AiStatusView.as_view(), name="ai-status"),
    path("api/v1/admin/ai/product-copy", ai.ProductCopyView.as_view(), name="ai-product-copy"),
    path(
        "api/v1/admin/analytics/sales", analytics.SalesReportView.as_view(), name="analytics-sales"
    ),
    path(
        "api/v1/admin/analytics/export",
        analytics.ReportExportView.as_view(),
        name="analytics-export",
    ),
    path(
        "api/v1/admin/integrations/providers",
        integrations.IntegrationProvidersView.as_view(),
        name="integration-providers",
    ),
    path(
        "api/v1/admin/integrations/accounts",
        integrations.IntegrationAccountsView.as_view(),
        name="integration-accounts",
    ),
    path(
        "api/v1/admin/integrations/accounts/<uuid:account_id>",
        integrations.IntegrationAccountView.as_view(),
        name="integration-account",
    ),
    path(
        "api/v1/admin/integrations/accounts/<uuid:account_id>/test",
        integrations.IntegrationAccountTestView.as_view(),
        name="integration-account-test",
    ),
    path(
        "api/v1/admin/integrations/accounts/<uuid:account_id>/calls",
        integrations.IntegrationAccountCallsView.as_view(),
        name="integration-account-calls",
    ),
    path(
        "api/v1/admin/loyalty/settings",
        loyalty.LoyaltySettingsView.as_view(),
        name="loyalty-settings",
    ),
    path(
        "api/v1/admin/loyalty/accounts",
        loyalty.LoyaltyAccountsView.as_view(),
        name="loyalty-accounts",
    ),
    path(
        "api/v1/admin/loyalty/customer-search",
        loyalty.LoyaltyCustomerSearchView.as_view(),
        name="loyalty-customer-search",
    ),
    path(
        "api/v1/admin/loyalty/customers/<uuid:customer_id>",
        loyalty.LoyaltyCustomerView.as_view(),
        name="loyalty-customer",
    ),
    path(
        "api/v1/admin/loyalty/customers/<uuid:customer_id>/adjust",
        loyalty.LoyaltyAdjustView.as_view(),
        name="loyalty-adjust",
    ),
    path("api/v1/admin/audience", campaigns.AudienceView.as_view(), name="audience"),
    path(
        "api/v1/admin/campaigns/whatsapp-templates",
        campaigns.MarketingTemplatesView.as_view(),
        name="campaign-whatsapp-templates",
    ),
    path(
        "api/v1/admin/campaigns/settings",
        campaigns.CampaignSettingsView.as_view(),
        name="campaign-settings",
    ),
    path(
        "api/v1/admin/campaigns/preview",
        campaigns.CampaignPreviewView.as_view(),
        name="campaign-preview",
    ),
    path("api/v1/admin/campaigns", campaigns.CampaignsView.as_view(), name="campaigns"),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>",
        campaigns.CampaignDetailView.as_view(),
        name="campaign",
    ),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>/test",
        campaigns.CampaignTestView.as_view(),
        name="campaign-test",
    ),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>/schedule",
        campaigns.CampaignScheduleView.as_view(),
        name="campaign-schedule",
    ),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>/unschedule",
        campaigns.CampaignUnscheduleView.as_view(),
        name="campaign-unschedule",
    ),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>/pause",
        campaigns.CampaignPauseView.as_view(),
        name="campaign-pause",
    ),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>/resume",
        campaigns.CampaignResumeView.as_view(),
        name="campaign-resume",
    ),
    path(
        "api/v1/admin/campaigns/<uuid:campaign_id>/cancel",
        campaigns.CampaignCancelView.as_view(),
        name="campaign-cancel",
    ),
    path(
        "api/v1/admin/audience/consents",
        campaigns.ConsentHistoryView.as_view(),
        name="audience-consents",
    ),
    path(
        "api/v1/admin/audience/export", campaigns.OptInExportView.as_view(), name="audience-export"
    ),
    path("api/v1/admin/audience/segments", campaigns.SegmentsView.as_view(), name="segments"),
    path(
        "api/v1/admin/audience/segments/preview",
        campaigns.SegmentPreviewView.as_view(),
        name="segment-preview",
    ),
    path(
        "api/v1/admin/audience/segments/<uuid:segment_id>",
        campaigns.SegmentDetailView.as_view(),
        name="segment",
    ),
    path(
        "api/v1/admin/referrals/settings",
        referrals.ReferralSettingsView.as_view(),
        name="referral-settings",
    ),
    path("api/v1/admin/referrals", referrals.ReferralsView.as_view(), name="referrals"),
    path(
        "api/v1/admin/referrals/<uuid:referral_id>/approve",
        referrals.ReferralApproveView.as_view(),
        name="referral-approve",
    ),
    path(
        "api/v1/admin/referrals/<uuid:referral_id>/refuse",
        referrals.ReferralRefuseView.as_view(),
        name="referral-refuse",
    ),
    path(
        "api/v1/admin/gift-cards/settings",
        gift_cards.GiftCardSettingsView.as_view(),
        name="gift-card-settings",
    ),
    path("api/v1/admin/gift-cards", gift_cards.GiftCardsView.as_view(), name="gift-cards"),
    path(
        "api/v1/admin/gift-cards/<uuid:card_id>",
        gift_cards.GiftCardDetailView.as_view(),
        name="gift-card",
    ),
    path(
        "api/v1/admin/gift-cards/<uuid:card_id>/status",
        gift_cards.GiftCardStatusView.as_view(),
        name="gift-card-status",
    ),
    path(
        "api/v1/admin/gift-cards/<uuid:card_id>/adjust",
        gift_cards.GiftCardAdjustView.as_view(),
        name="gift-card-adjust",
    ),
    path(
        "api/v1/admin/gift-cards/<uuid:card_id>/resend",
        gift_cards.GiftCardResendView.as_view(),
        name="gift-card-resend",
    ),
    path(
        "api/v1/admin/integrations/whatsapp",
        whatsapp.WhatsAppSettingsView.as_view(),
        name="whatsapp-settings",
    ),
    path(
        "api/v1/admin/integrations/whatsapp/templates",
        whatsapp.WhatsAppTemplatesView.as_view(),
        name="whatsapp-templates",
    ),
    path(
        "api/v1/admin/integrations/whatsapp/messages",
        whatsapp.WhatsAppMessagesView.as_view(),
        name="whatsapp-messages",
    ),
    path(
        "api/v1/admin/integrations/courier-settings",
        courier_api.CourierSettingsView.as_view(),
        name="courier-settings",
    ),
    path(
        "api/v1/admin/orders/delivery-problems",
        courier_api.DeliveryProblemsView.as_view(),
        name="delivery-problems",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/courier-rates",
        courier_api.OrderCourierRatesView.as_view(),
        name="order-courier-rates",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/courier",
        courier_api.OrderCourierBookView.as_view(),
        name="order-courier-book",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/pickup",
        courier_api.ShipmentPickupView.as_view(),
        name="shipment-pickup",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/courier-label",
        courier_api.ShipmentCourierLabelView.as_view(),
        name="shipment-courier-label",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/courier-cancel",
        courier_api.ShipmentCourierCancelView.as_view(),
        name="shipment-courier-cancel",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/track",
        courier_api.ShipmentTrackView.as_view(),
        name="shipment-track",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/ndr",
        courier_api.ShipmentNdrView.as_view(),
        name="shipment-ndr",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/received-back",
        courier_api.ShipmentReceivedBackView.as_view(),
        name="shipment-received-back",
    ),
    path(
        "api/v1/admin/integrations/accounts/<uuid:account_id>/rates",
        integrations.IntegrationAccountRatesView.as_view(),
        name="integration-account-rates",
    ),
    path(
        "api/v1/admin/webhooks/events",
        webhooks.WebhookEventTypesView.as_view(),
        name="webhook-events",
    ),
    path(
        "api/v1/admin/webhooks/endpoints",
        webhooks.WebhookEndpointsView.as_view(),
        name="webhook-endpoints",
    ),
    path(
        "api/v1/admin/webhooks/endpoints/<uuid:endpoint_id>",
        webhooks.WebhookEndpointView.as_view(),
        name="webhook-endpoint",
    ),
    path(
        "api/v1/admin/webhooks/endpoints/<uuid:endpoint_id>/rotate-secret",
        webhooks.WebhookEndpointRotateView.as_view(),
        name="webhook-endpoint-rotate",
    ),
    path(
        "api/v1/admin/webhooks/endpoints/<uuid:endpoint_id>/test",
        webhooks.WebhookEndpointTestView.as_view(),
        name="webhook-endpoint-test",
    ),
    path(
        "api/v1/admin/webhooks/deliveries",
        webhooks.WebhookDeliveriesView.as_view(),
        name="webhook-deliveries",
    ),
    path(
        "api/v1/admin/webhooks/deliveries/<uuid:delivery_id>",
        webhooks.WebhookDeliveryView.as_view(),
        name="webhook-delivery",
    ),
    path(
        "api/v1/admin/webhooks/deliveries/<uuid:delivery_id>/resend",
        webhooks.WebhookDeliveryResendView.as_view(),
        name="webhook-delivery-resend",
    ),
    path("api/v1/admin/api-keys/scopes", public_api.ApiScopesView.as_view(), name="api-scopes"),
    path("api/v1/admin/api-keys", public_api.ApiKeysView.as_view(), name="api-keys"),
    path(
        "api/v1/admin/api-keys/<uuid:key_id>/revoke",
        public_api.ApiKeyRevokeView.as_view(),
        name="api-key-revoke",
    ),
    path("api/v1/admin/pos/context", pos.PosContextView.as_view(), name="pos-context"),
    path("api/v1/admin/pos/lookup", pos.PosLookupView.as_view(), name="pos-lookup"),
    path("api/v1/admin/pos/quote", pos.PosQuoteView.as_view(), name="pos-quote"),
    path("api/v1/admin/pos/sales", pos.PosSaleView.as_view(), name="pos-sales"),
    path("api/v1/admin/pos/recent", pos.PosRecentView.as_view(), name="pos-recent"),
    path("api/v1/admin/pos/settings", pos.PosSettingsView.as_view(), name="pos-settings"),
    path("api/v1/admin/pos/shifts", pos.ShiftListView.as_view(), name="pos-shifts"),
    path(
        "api/v1/admin/pos/shifts/<uuid:shift_id>",
        pos.ShiftDetailView.as_view(),
        name="pos-shift",
    ),
    path(
        "api/v1/admin/pos/shifts/<uuid:shift_id>/cash",
        pos.ShiftCashView.as_view(),
        name="pos-shift-cash",
    ),
    path(
        "api/v1/admin/pos/shifts/<uuid:shift_id>/close",
        pos.ShiftCloseView.as_view(),
        name="pos-shift-close",
    ),
    path("api/v1/admin/pos/till/find", pos.TillFindView.as_view(), name="pos-till-find"),
    path(
        "api/v1/admin/pos/sales/<uuid:order_id>/refund",
        pos.TillRefundView.as_view(),
        name="pos-till-refund",
    ),
    path(
        "api/v1/admin/pos/sales/<uuid:order_id>/receipt-data",
        pos.ReceiptDataView.as_view(),
        name="pos-receipt-data",
    ),
    path(
        "api/v1/admin/pos/sales/<uuid:order_id>/receipt",
        pos.PosReceiptView.as_view(),
        name="pos-receipt",
    ),
    path(
        "api/v1/admin/marketing/settings",
        promotions.MarketingSettingsView.as_view(),
        name="marketing-settings",
    ),
    path(
        "api/v1/admin/marketplace/payout-settings",
        marketplace.PayoutSettingsView.as_view(),
        name="marketplace-payout-settings",
    ),
    path(
        "api/v1/admin/marketplace/settings",
        marketplace.MarketplaceSettingsView.as_view(),
        name="marketplace-settings",
    ),
    path(
        "api/v1/admin/orders/<uuid:order_id>/shipments/<uuid:shipment_id>/label",
        marketplace.ShippingLabelView.as_view(),
        name="shipping-label",
    ),
    path("api/v1/admin/", include(router.urls)),
]
