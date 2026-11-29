# ADR 0005 — Platform cross-tenant access and staff MFA

- Status: accepted (Phase 2)

## Cross-tenant access for Super Admin APIs

Platform screens (support queue, analytics, subscriptions, audit browser) must read rows owned by
many tenants, which RLS hides in the `PLATFORM` context.

**Decision.** Platform views that need tenant rows mix in `CrossTenantMixin`
(`apps/accounts/api/base.py`). It enters `rls_bypass()` in `initial()` **after** host, realm,
authentication and per-action permission checks have passed, and leaves it in
`finalize_response()` — or in `handle_exception()` with the exception, so the bypass savepoint
rolls back with a failed handler. Nothing else in the request runs with the bypass.

Every platform viewset declares `action_permissions`; an action without a declared permission is
denied (`DenyAll`). Tenant-admin viewsets follow the same pattern without the bypass, so they stay
limited to their own tenant by the managers and RLS.

## Staff MFA (TOTP)

- RFC 6238 TOTP via `pyotp`; secrets Fernet-encrypted at rest (`MFA_ENCRYPTION_KEY`, required in
  production; derived from `SECRET_KEY` only in development).
- Password step returns an `mfa_token` (signed JWT, `typ=mfa`, 5 min, bound to user, realm,
  purpose and `token_version`, single-use) instead of session tokens.
- Codes accepted within ±1 time step; a time step is never accepted twice per user (replay
  protection); 5 failures lock MFA attempts for 15 minutes; 10 single-use recovery codes (hashed).
- `security.platform_mfa_required` (platform setting; default on in production) forces enrolment
  at sign-in. While required, MFA cannot be disabled.
- Disabling MFA requires the password and a current code and ends every session.

Trade-off: when MFA is mandatory, the first enrolment happens with only the password (trust on
first use). Platform staff accounts are created by trusted operators; invitation-based enrolment
can replace this when platform staff management ships (Phase 3).
