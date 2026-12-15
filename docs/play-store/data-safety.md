# Data safety form answers

For Play Console → Policy → App content → Data safety. These answers match the code as of
Phase 16 (December 2026). Check them again whenever the apps start collecting something new.

Background: data passed only to **service providers** that process it on the store's behalf
(hosting, payment gateway, Firebase Cloud Messaging) does not count as "shared" in Play's terms.
Neither app shows ads, uses analytics or crash-reporting SDKs, or reads location, contacts,
camera, microphone or files beyond a photo the seller picks.

## Customer app

**Data collection and security**

| Question | Answer |
|---|---|
| Does your app collect or share any of the required user data types? | Yes |
| Is all of the user data collected by your app encrypted in transit? | Yes (HTTPS only; release builds refuse plain HTTP) |
| Do you provide a way for users to request that their data is deleted? | Yes |
| Account deletion URL | `https://[[store host]]/account/delete` |

**Data types** (all: collected, not shared, not processed ephemerally unless noted):

| Category → type | Required or optional | Purposes |
|---|---|---|
| Personal info → Name | Optional at sign-up, required for delivery | App functionality, Account management |
| Personal info → Email address | Required | App functionality, Account management, Communications (order emails) |
| Personal info → Phone number | Required for delivery | App functionality (delivery contact) |
| Personal info → Address | Required for delivery | App functionality |
| Financial info → Purchase history | Required | App functionality |
| Financial info → User payment info | Optional (only for online payment) | App functionality. The Razorpay SDK collects card/UPI details; the store's server never sees card numbers. Check Razorpay's current Play data-disclosure guidance before submitting and match it. |
| Device or other IDs → Device or other IDs | Optional (only if notifications are allowed) | App functionality (push notifications through Firebase Cloud Messaging) |

Not collected: location, web browsing, contacts, photos, videos, audio, files, calendar, health,
messages, app activity, app info and performance (no crash or analytics SDK).

**What account deletion does** (for the "deletion" explanation, if asked): it removes name,
email, phone, password, saved addresses, wishlist, cart, reviews and push token at once. Order
records are kept because tax law requires them; they are not used for anything else.

## Seller app

| Question | Answer |
|---|---|
| Collects or shares required user data types? | Yes |
| Encrypted in transit? | Yes |
| Can users request deletion? | Yes: sellers write to `[[support email]]`; the store closes the seller account. Accounts are not created in the app (sellers apply on the website), so in-app deletion is not required. |
| Account deletion URL | `https://[[store host]]/policies/privacy` (the privacy policy explains how to ask), or a dedicated page if the store adds one. |

**Data types:**

| Category → type | Required or optional | Purposes |
|---|---|---|
| Personal info → Name, Email address | Required | App functionality, Account management |
| Photos and videos → Photos | Optional (product photos the seller uploads) | App functionality |
| Financial info → Purchase history | Required (orders to fulfil, earnings) | App functionality |
| Device or other IDs | Optional (notifications) | App functionality |

The seller app also *shows* customers' delivery names, phone numbers and addresses for orders the
seller ships. That is data the seller accesses, not data the app collects from the seller; the
store's privacy policy covers it.
