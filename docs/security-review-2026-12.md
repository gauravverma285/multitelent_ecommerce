# Security review, December 2026 (Phase 16, step 6)

Scope: the platform code at the end of Phase 16 and the live site eco.atro.in. This is an internal
review against the OWASP checklist. It is not a paid penetration test; whether to buy one stays
the owner's decision.

## Dependency audits

| Area | Tool | Found | Done |
|---|---|---|---|
| Backend | `pip-audit` on the installed packages | Django 5.2.19 (7 advisories), Django REST framework 3.16.1 (5), Pillow 12.3.0 (42; Pillow decodes every uploaded image) | Upgraded to Django 5.2.20, DRF 3.17.2, Pillow 13.0.0. All 419 tests pass; the OpenAPI schema is unchanged. |
| Web, production dependencies | `pnpm audit --prod` | none | none needed |
| Web, development tools | `pnpm audit` | cross-spawn 7.0.6 (1 critical, 2 high: command injection on Windows), minimatch 11.0.9 (low); both arrive through eslint | Updated within their ranges to cross-spawn 7.1.2 and minimatch 11.0.13. Development runs on Windows, so this mattered locally even though production never runs eslint. |
| Apps | `flutter pub outdated` | minor versions behind (go_router 18.1.4 → 18.2.1 and transitive packages); `pub` reports no security advisories | Left as is. Upgrade with the next app release. |

## Live check of eco.atro.in

| Check | Result |
|---|---|
| HTTP → HTTPS | 308 redirect |
| TLS | 1.0 and 1.1 refused; 1.2 and 1.3 accepted. Let's Encrypt certificate, valid to March 2027, renewed by Caddy. |
| API headers | HSTS (1 year), nosniff, `X-Frame-Options: DENY`, referrer policy, COOP |
| Page headers | nosniff, `X-Frame-Options`, referrer and permissions policies. **No HSTS and no Content-Security-Policy** (finding 1). |
| Cookies | Auth cookies are `HttpOnly`, `Secure` in production and `SameSite=Lax`; the refresh cookie is limited to the auth path; the CSRF cookie is readable on purpose (double submit). |

## Findings and fixes

1. **Pages had no HSTS or CSP** (low). The storefront and admin now send
   `Strict-Transport-Security: max-age=31536000` and a narrow CSP
   (`frame-ancestors`, `object-src 'none'`, `base-uri 'self'`). This CSP cannot break scripts or
   the Razorpay checkout. A full script CSP needs nonces through Next.js and is left for later.
2. **HSTS `includeSubDomains` on store custom domains** (low). The API sent `includeSubDomains` on
   every host. On a store's own apex domain that would force HTTPS on the owner's other
   subdomains (mail, blog). It is now opt-in with `SECURE_HSTS_INCLUDE_SUBDOMAINS`, default off.
3. **Open redirect after sign-in** (medium). `?next=/\evil.example` passed the check in both the
   storefront and the admin. Browsers read a backslash as a slash, so after signing in the person
   would be sent to another site. Fixed with one shared `safeLocalPath` (no backslashes, no
   control characters, no `//`), with tests. The apps were not affected: their router only
   navigates inside the app.
4. **Decompression-bomb images** (informational). DRF's image field already refuses images whose
   header claims a huge size, with a 400 error. The upload service now refuses them on its own
   as well, in case another caller skips the serializer. Tests cover both.
5. **Missing account deletion** (compliance). Found while preparing the Play listing and fixed in
   step 5: shoppers can delete their account in the app and on the web.

## Reviewed and found sound

- **Auth.**
  - Login lockout and throttling.
  - Reset and verification tokens are single-use and expire; they are stored only as hashes and
    locked while being used.
  - JWTs: the algorithm is pinned, the audience is checked per realm, claims are required, and a
    `token_version` makes revocation take effect at once.
  - TOTP MFA secrets are encrypted, and the keys can be rotated (step 1).
- **Payments.**
  - Razorpay checkout and webhook signatures are HMAC-SHA256, compared in constant time; an
    empty secret is refused.
  - Each webhook event is processed once (unique event id).
  - The captured amount and currency must match the server's own payment record.
  - Order totals are computed on the server.
- **Guest order links.** The keys are random, stored as SHA-256 hashes and compared in constant
  time. Links only open orders that have no account.
- **Uploads.**
  - The size limit is 5 MB and 6000 px.
  - Images are decoded with Pillow, then re-encoded, which drops metadata and anything hidden
    after the image.
  - Only JPEG, PNG, WebP and GIF are accepted, and files are stored in each store's own folder.
- **CSV.** All three exports (catalogue, stock movements, analytics) neutralise spreadsheet
  formulas.
- **SSRF.** The server only calls fixed hosts (Razorpay, FCM). Stores' SMTP hosts must be public
  DNS names that resolve to public addresses, on mail ports only.
- **Tenant isolation.** Postgres row-level security on every store table, covered by the
  isolation tests from earlier phases.
