# WhatsApp Cloud API fixtures

Responses shaped like the examples in Meta's documentation (developers.facebook.com, read
2026-12-18). The documentation pages could only be summarised (field names and values), so each
file reproduces the documented fields rather than a verbatim copy:

- `phone_number.json`: `GET /<phone-number-id>?fields=display_phone_number,verified_name,quality_rating`.
- `send.json`: the documented success response of `POST /<phone-number-id>/messages`
  (`messaging_product`, `contacts[].input/wa_id`, `messages[].id`).
- `templates.json`: `GET /<waba-id>/message_templates` (`data[]` of templates with `name`,
  `language`, `status`, `category`, `components`, plus `paging`). Statuses come from the
  documented enum; one template is PENDING and must not be offered.
- `status_delivered.json`, `status_failed.json`: the messages webhook's `statuses` examples
  (delivered with conversation/pricing; failed with error 131049 and its documented title).
- `inbound_text.json`: the messages webhook's inbound text message example (body changed to STOP).
- `error_rate_limit.json`, `error_token.json`: Graph API error objects for code 130429 ("Rate
  limit hit") and code 190 (an invalid access token, OAuthException).

Phone numbers and ids are replaced with the test store's values where a test needs them to match.

Phase 14 (WhatsApp campaigns, error codes page read 2026-12-19):

- `templates_marketing.json`: the template list with an approved MARKETING template
  (`winter_offer`, three placeholders, header and footer), a PENDING and a REJECTED marketing
  template (neither may be offered) and a UTILITY one.
- `error_marketing_limit.json`, `error_marketing_opt_out.json`: Graph API error objects for codes
  131049 (not delivered "to maintain healthy ecosystem engagement", Meta's per-person marketing
  limit) and 131050 (the recipient stopped this business's marketing messages), with the
  documented wording. Meta may report these in the send response, in the webhook, or both.
