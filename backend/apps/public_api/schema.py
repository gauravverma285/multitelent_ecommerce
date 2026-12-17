"""OpenAPI description of API key authentication."""

from drf_spectacular.extensions import OpenApiAuthenticationExtension


class ApiKeyAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "apps.public_api.authentication.ApiKeyAuthentication"
    name = "apiKey"

    def get_security_definition(self, auto_schema):  # type: ignore[no-untyped-def]
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "ck_...",
            "description": (
                "Send `Authorization: Bearer <API key>`. Keys are created in the store admin "
                "(Settings → API keys) and work only on that store's own domain. Each key has "
                "scopes, and acts with its creator's permissions."
            ),
        }
