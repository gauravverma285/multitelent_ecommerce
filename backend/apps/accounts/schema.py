"""OpenAPI description of JWTAuthentication."""

from drf_spectacular.extensions import OpenApiAuthenticationExtension


class JWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "apps.accounts.authentication.JWTAuthentication"
    name = "bearerAuth"

    def get_security_definition(self, auto_schema):  # type: ignore[no-untyped-def]
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": (
                "Mobile clients send `Authorization: Bearer <token>`. Browsers use the "
                "HttpOnly `at_<realm>` cookie plus the `X-CSRF-Token` header (value of the "
                "`csrf_token` cookie) on unsafe methods."
            ),
        }
