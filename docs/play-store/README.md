# Google Play release kit

Everything needed to publish a store's two Android apps on Google Play:

| File | What it is for |
|---|---|
| [release-guide.md](release-guide.md) | Step-by-step: build the bundles, create the apps in Play Console, internal testing, production. |
| [listing.md](listing.md) | Store listing text (short and full descriptions), graphics and screenshot list. |
| [data-safety.md](data-safety.md) | Answers for the Data safety form, matching what the apps actually collect. |
| [app-content.md](app-content.md) | The other App content forms: content rating, target audience, ads, account deletion, and so on. |

The apps:

| App | Default app id | Default name | Sign-up in the app |
|---|---|---|---|
| Customer app (`mobile/apps/customer_app`) | `com.commerceplatform.customer_app` | Shop | Yes, so in-app account deletion is required (it is built: My account → Delete account). |
| Seller app (`mobile/apps/seller_app`) | `com.commerceplatform.seller_app` | Seller | No (sellers apply on the store website). |

Values marked `[[like this]]` must be filled in by the store owner before submitting.
