# ADR 0002 — Per-tenant identities, realm-bound JWTs, rotating refresh sessions

- Status: accepted (Phase 1)

## Identity model

- One `accounts.User` table. Every non-platform user belongs to exactly one tenant.
- Uniqueness: `email` among platform staff (`tenant IS NULL`), and
  `(tenant, principal_type, email)` within a tenant. The same person can therefore hold
  independent accounts in two stores, and a store owner can also shop as a customer.
- Principal types: `platform_staff`, `tenant_staff`, `customer`, `seller` (Phase 9).
- Trade-off accepted: a merchant operating two *separate tenants* has two logins. Multi-store
  inside one tenant (Phase 10) covers most such cases.

## Realms

A realm binds principal type, host kind, API namespace and token audience:

| Realm          | Principal       | Host            | API prefix          |
| -------------- | --------------- | --------------- | ------------------- |
| `platform`     | platform_staff  | console host    | `/api/v1/platform`  |
| `tenant_staff` | tenant_staff    | tenant host     | `/api/v1/admin`     |
| `customer`     | customer        | tenant host     | `/api/v1/store`     |
| `seller`       | seller          | tenant host     | `/api/v1/seller` (Phase 9) |

Views of one realm return 404 on the other host kind.

## Tokens

- **Access token:** RS256 JWT with a `kid` header (key rotation via `JWT_VERIFICATION_KEYS`),
  10-minute lifetime. Claims: `iss, aud(realm), sub, tid, ptype, sid, ver, jti, iat, exp, typ`.
  Permissions are **not** embedded; they are resolved server-side and cached.
- Verification: signature, issuer, audience = view realm, `tid` = tenant resolved from Host,
  user loaded through the tenant-scoped manager, user active, `ver == user.token_version`,
  session id not in the revocation cache.
- **Refresh token:** 384-bit random string; only its SHA-256 is stored (`AuthSession`). Every
  refresh rotates it inside the same *family*. Presenting a rotated token is treated as theft:
  the whole family is revoked and audited. Sliding 30-day lifetime, 90-day absolute family cap.
- **Revocation:** logout revokes the session and pushes its id to the revocation cache (access
  token dies immediately); logout-all and password change bump `token_version`.

## Transport

- **Browsers:** HttpOnly `at_<realm>` (path `/`) and `rt_<realm>` (path `<prefix>/auth/`)
  cookies, `SameSite=Lax`, `Secure` outside local development. Unsafe requests authenticated by
  cookie require the double-submit `X-CSRF-Token` header matching the `csrf_token` cookie.
- **Mobile:** `token_transport: "body"`; tokens stored in Keychain/Keystore via
  `flutter_secure_storage`; `Authorization: Bearer`. The client refreshes in a single flight so
  concurrent 401s never present the same refresh token twice.

## Hardening

Argon2 password hashing, Django password validators (min length 10), generic login errors,
constant-time dummy hash for unknown accounts, per-IP DRF throttles plus per-account lockout
(5 failures / 15 min), audit entries for every auth event.

## Deferred

TOTP MFA for platform staff (Phase 2). Seller onboarding (Phase 9).
