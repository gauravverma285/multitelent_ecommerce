# Releasing the apps on Google Play

Written for the store owner (who has the Google Play developer account) and whoever builds the
apps. Do the customer app first; the seller app follows the same steps.

## 0. Decide the app id and name: they are permanent

Google Play never lets an app id change after the first upload. Choose before building:

- **App id**, for example `in.atro.eco.shop` (customer) and `in.atro.eco.seller` (seller). Use a
  domain you control, reversed. The defaults (`com.commerceplatform.*`) are the platform's own and
  should not be used for a store's listing.
- **App name** shown under the icon, for example `Eco Shop`. It can be changed later.

A new app id needs its own Firebase Android app, otherwise push notifications do not work:

1. Firebase console → the platform's project → Project settings → Add app → Android.
2. Package name: the new app id. Download nothing; note the new **App ID** (`1:…:android:…`).
3. Put it in `mobile/apps/<app>/tenants/firebase.json` (git-ignored) as `FIREBASE_APP_ID`. The
   other values (project id, sender id, API key) stay the same.

The server needs no change: it sends to device tokens, whatever the app id.

## 1. Requirements already met by the build

- **Target SDK 36** (Android 16), pinned in both apps' `android/app/build.gradle.kts`. Google Play
  requires it for new apps and updates from 31 August 2026. When Play raises the floor, raise
  `playTargetSdk` there and test on a phone.
- **Release signing** with the upload key from `android/key.properties` (git-ignored; the
  keystore lives outside the repository). Without that file, release builds use the debug key and
  Play rejects them.
- **HTTPS only** in release builds; no location, camera or contacts permissions; no ads SDK; no
  analytics SDK.
- **Account deletion** in the customer app and on the web at `https://<store host>/account/delete`.

## 2. Set the version

The version comes from `version:` in the app's `pubspec.yaml`, as `name+code`, for example
`1.0.0+1`. Every upload to Play needs a **higher code** (the number after `+`) than any upload
before, on any track. Raise the name when the change is visible to users.

## 3. Build the bundles

Play takes Android App Bundles (`.aab`), not APKs. From `mobile/apps/customer_app`:

```sh
flutter build appbundle --release \
  --dart-define=TENANT_HOST=<store host, e.g. eco.atro.in> \
  --dart-define-from-file=tenants/firebase.json \
  -P appId=<app id> -P "appLabel=<app name>"
```

The same for `mobile/apps/seller_app` with its own app id and name. On a machine with little
memory, set `GRADLE_OPTS=-Dorg.gradle.workers.max=1` first and run `./gradlew --stop` in
`android/` afterwards.

The bundle is at `build/app/outputs/bundle/release/app-release.aab`. Check the signature:

```sh
jarsigner -verify -verbose:summary build/app/outputs/bundle/release/app-release.aab
```

It must say `jar verified` and name the upload certificate, not `Android Debug`.

## 4. Upload key and Play App Signing

- The keystore in `key.properties` becomes the **upload key**. Play App Signing (on by default
  for new apps) keeps the real app-signing key at Google and re-signs what you upload.
- Keep the upload keystore and its passwords backed up somewhere safe outside this computer. If it
  is lost, Play support can reset the upload key, but that takes days.
- After the first upload, Play Console → Test and release → App integrity shows the app-signing
  certificate's SHA-256. If Google sign-in or app links are added later, they need that
  fingerprint, not the upload key's.

## 5. Create the app in Play Console

1. Play Console → Create app. Name, default language English (India), App, Free.
2. Accept the declarations.
3. Fill in the store listing from [listing.md](listing.md).
4. Policy → App content: answer every form from [app-content.md](app-content.md) and
   [data-safety.md](data-safety.md). The privacy policy URL is
   `https://<store host>/policies/privacy`. **Publish the privacy policy in the store admin
   first** (Settings → Policies); the page returns 404 until it is published.

## 6. Internal testing first

1. Test and release → Testing → Internal testing → Create new release, and upload the `.aab`.
2. Testers: add a list of Google account emails (up to 100). Copy the opt-in link and open it on
   each tester's phone.
3. Install from Play, then check: sign up, sign in, browse, add to cart, check out (cash on
   delivery and online payment), order notification arrives, policies open, account deletion
   works (use a throwaway account).
4. Look at Play Console → Android vitals and the pre-launch report for crashes and warnings.

**New personal developer accounts** (created after November 2023) must run a closed test with at
least 12 testers for 14 days in a row before production access is granted. Organisation accounts
are exempt. If this applies, create a closed testing track after the internal test and invite
the testers there.

## 7. Production

1. Test and release → Production → Create new release; promote the tested bundle.
2. Countries: India (and others if the store ships there).
3. Send for review. The first review usually takes from a few days up to a week or more.

## 8. Updates

Raise the version code, build, upload to internal testing, check, then promote to production.
Use a staged rollout (for example 20%) for big changes and watch Android vitals before going to
100%.
