"""The store's public API (/api/public/v1): API-key authentication, served on store domains.

Kept in its own URL configuration so its OpenAPI document lists only these endpoints.
"""

from django.urls import path

from apps.public_api import api as public

V = "api/public/v1"
products = public.PublicProductViewSet
stock = public.PublicStockViewSet
orders = public.PublicOrderViewSet
customers = public.PublicCustomerViewSet

urlpatterns = [
    path(f"{V}/products", products.as_view({"get": "list", "post": "create"}), name="products"),
    path(
        f"{V}/products/<uuid:pk>",
        products.as_view({"get": "retrieve", "put": "update"}),
        name="product",
    ),
    path(f"{V}/stock", stock.as_view({"get": "list"}), name="stock"),
    path(f"{V}/stock/adjust", stock.as_view({"post": "adjust"}), name="stock-adjust"),
    path(f"{V}/stock/<uuid:pk>", stock.as_view({"get": "retrieve"}), name="stock-item"),
    path(f"{V}/orders", orders.as_view({"get": "list"}), name="orders"),
    path(f"{V}/orders/<uuid:pk>", orders.as_view({"get": "retrieve"}), name="order"),
    path(
        f"{V}/orders/<uuid:pk>/status",
        orders.as_view({"post": "set_status"}),
        name="order-status",
    ),
    path(f"{V}/orders/<uuid:pk>/shipments", orders.as_view({"post": "ship"}), name="order-ship"),
    path(
        f"{V}/orders/<uuid:pk>/shipments/<uuid:shipment_id>",
        orders.as_view({"patch": "shipment_status"}),
        name="order-shipment",
    ),
    path(f"{V}/customers", customers.as_view({"get": "list"}), name="customers"),
    path(f"{V}/customers/<uuid:pk>", customers.as_view({"get": "retrieve"}), name="customer"),
]
