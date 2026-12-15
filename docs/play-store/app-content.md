# Other App content forms

Play Console → Policy → App content. Same answers for both apps unless noted.

| Form | Answer |
|---|---|
| Privacy policy | `https://[[store host]]/policies/privacy` (publish it in the store admin first: Settings → Policies) |
| App access | Customer app: "All or some functionality is restricted" → give a test shopper account (email and password) that reviewers can use; browsing works without one. Seller app: restricted → give a test seller account of an approved test seller. Create both on the live store, with no real customer data. |
| Ads | No, the app does not contain ads |
| Content rating | Questionnaire category: **All other app types** (shopping/utility). Answer No to violence, sexual content, language, controlled substances, gambling. "Users can interact or exchange content": No (no chat or public profiles; reviews are written on the website). "Shares user location": No. "Allows purchases of digital goods": No (physical goods only). Expected rating: Everyone / 3+. If the store sells age-restricted goods (for example alcohol or tobacco), answer the controlled-substances questions honestly instead. |
| Target audience | 18 and over (the store sells to adults who can pay; the terms require 18+). Not designed for children. |
| News app | No |
| COVID-19 contact tracing | No |
| Data safety | See [data-safety.md](data-safety.md) |
| Government app | No |
| Financial features | Customer app: none of the listed financial products (it is a shop, not a payment service; Razorpay handles payments). Seller app: none. |
| Health | No health features |
| Account deletion | Customer app: in the app (My account → Delete account) and at `https://[[store host]]/account/delete`. Seller app: no in-app sign-up. |
| Advertising ID | No. The release manifests declare no `AD_ID` permission (see the table below). |
| Notifications | Android 13+ asks the user's permission before the first notification; the app works without it. |

## Permissions in the release builds

Checked in the merged release manifests (December 2026):

| Permission | App | Comes from | Why |
|---|---|---|---|
| `INTERNET`, `ACCESS_NETWORK_STATE`, `WAKE_LOCK` | both | the app, Firebase | talking to the store, receiving pushes |
| `POST_NOTIFICATIONS`, `c2dm.permission.RECEIVE` | both | Firebase Cloud Messaging | push notifications (Android 13+ asks the user) |
| `NFC`, `READ_BASIC_PHONE_STATE` | customer | Razorpay SDK | payment methods; both are install-time permissions with no prompt, and neither reveals the phone number or SIM identifiers |

No `AD_ID`, location, camera, contacts or storage permissions. The seller app picks product
photos through the system photo picker, which needs no permission.
