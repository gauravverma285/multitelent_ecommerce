# Email sending

Two senders:

| Sender | Used for | Configured in |
| --- | --- | --- |
| **Platform sender** | Console (super admin) emails; every store email when the store has no SMTP of its own, or when its server fails | `EMAIL_URL` and `DEFAULT_FROM_EMAIL` in the server `.env` |
| **Store's own SMTP** | That store's emails: staff and owner invitations, password resets, email verification, low-stock digests, cart reminders | Store admin → **Email settings** |

When the platform sends for a store, the store's name is shown as the sender name and the platform address as the sender.

## Store email settings

Admin → **Email settings** (permission `tenant.email.manage_settings`; the Owner role has it).

- Presets fill in the server for Gmail, Microsoft 365, Zoho (India) and Brevo.
- The password is encrypted (`EMAIL_ENCRYPTION_KEY`) and never returned by the API or written to the audit log.
- **Send test email** sends to the signed-in staff member through the store's server only (no fallback), at most 5 times per 10 minutes.
- If the store's server fails during normal sending, the email is sent by the platform instead, and the error is shown on the settings page until a send succeeds.
- Gmail needs two-step verification and an App password, and sends from the account's own address.

## Safety

The mail server is entered by the store, so the platform treats it as untrusted:

- The host must be a public DNS name that resolves only to public addresses. IP addresses, internal names (such as `redis`) and private ranges are refused.
- Only ports 587, 465, 2525 and 25 are allowed.
- TLS is required (STARTTLS or SSL/TLS), and the certificate is verified.
- The connection goes to the address that was checked, so a DNS change between check and connect cannot redirect it.
- `STORE_SMTP_ALLOW_PRIVATE_HOSTS` allows private hosts for local development (for example Mailpit). Production refuses to start with it on.

Code: `backend/apps/notifications/mail.py`; tests: `backend/tests/test_store_email.py`, `web/e2e/tests/email-settings.spec.ts`.
