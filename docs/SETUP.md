# Setup

One-time configuration for services the app depends on.

## Development builds

Expo Go works for email, Google (through Supabase's sign-in page in a browser) and, on iPhone, Apple sign-in. Google's native sign-in sheet needs a development build (`npm run ios` or `npm run android` locally, or `npx eas-cli@latest build --profile development`). Web supports email and Google.

To test on a physical phone, run the backend with `docker compose up -d` (it listens on your LAN; use a network you trust) and set `EXPO_PUBLIC_API_URL` to your computer's LAN IP, e.g. `http://192.168.1.20:8000`.

## Sign-in

The app signs in with Supabase (Apple, Google, or a 6-digit email code), then calls the backend's `/me` with the Supabase access token. The backend verifies the token and creates the user row on first sign-in.

1. **Supabase keys.** Backend: `SUPABASE_URL` and `SUPABASE_SECRET_KEY` in `backend/.env` and on Railway. App: `EXPO_PUBLIC_SUPABASE_URL` and `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (the publishable key, never the secret one) in `mobile/.env.local`, plus `EXPO_PUBLIC_API_URL`.
2. **Email.** Supabase only allows template edits once custom SMTP is set up (Authentication → Emails → SMTP Settings). Then paste `supabase/templates/magic-link.html` into the "Magic Link" template and `supabase/templates/confirm-signup.html` into "Confirm signup" (a first sign-in uses the signup one). Suggested subjects: "Your Preppy Plate sign-in code" and "Welcome to Preppy Plate".
3. **Apple** (iOS). In the Apple Developer portal, turn on "Sign in with Apple" for the app ID `com.preppyplate.app` (set in `app.json`). In Supabase → Authentication → Sign In / Providers → Apple, enable it and add `com.preppyplate.app,host.exp.Exponent` under Client IDs (the second is Expo Go's app ID, so Apple sign-in also works there). Native sign-in needs no Apple secret key.
4. **Google.** In Google Cloud → APIs & Services → Credentials, create three OAuth client IDs: Web (with `https://<project-ref>.supabase.co/auth/v1/callback` as a redirect URI), iOS (bundle ID `com.preppyplate.app`) and Android (package `com.preppyplate.app` plus your build's SHA-1; `cd mobile/android && ./gradlew signingReport` shows it for local builds, `eas credentials` for EAS builds). The Android client is only needed for Android development builds. In Supabase's Google provider, enable it, put the Web client ID and secret in, add the iOS and Android client IDs to "Authorized Client IDs", and turn on "Skip nonce check" (the iOS Google SDK sets a nonce the app can't read). Set `EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID` and `EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID`; `app.config.ts` derives the iOS URL scheme from the iOS one, so rebuild after changing it. Under Supabase → Authentication → URL Configuration → Redirect URLs, add `http://localhost:8081` (web), `exp://**` (Expo Go) and `preppyplate://**` (builds), so Supabase sends you back to the app after Google sign-in.

## CI/CD

GitHub Actions (`.github/workflows/ci.yml`) runs backend lint + tests and the mobile type check on every PR and push to `main`. On `main`, once those pass, it deploys `backend/` to Railway.

One-time Railway setup:
1. Create a Railway project with a service for the backend and add a Postgres database. Set the service's `DATABASE_URL` to the Postgres URL with the `postgresql+asyncpg://` scheme.
   - CI uploads only the `backend/` folder (`railway up` runs from inside it), so leave the service's **Root Directory** empty. Railway finds `backend/Dockerfile` at the top of the upload and builds it.
   - Under **Deploy**, set **Healthcheck Path** to `/health` and the restart policy to **On Failure**. These are set in Railway, not in a config file.
2. In the Railway project settings, create a **project token**.
3. In GitHub → Settings → Secrets and variables → Actions, add the secret `RAILWAY_TOKEN` (the token) and the variable `RAILWAY_SERVICE` (the service name).

Plan generation (one time):
1. Set `ANTHROPIC_API_KEY` on the backend service, and `USDA_API_KEY` ([free key](https://fdc.nal.usda.gov/api-key-signup)) for USDA nutrition. A fast model (`ANTHROPIC_FAST_MODEL`, Claude Haiku 5.5 by default) matches each ingredient to its USDA entry. Without the USDA key, nutrition comes from Claude's estimates.
2. Add a Redis database to the Railway project, and set `REDIS_URL` on the backend service to its URL.
3. Add a second, empty service for the worker. Leave its **Root Directory** empty like the API's. Under **Deploy**, set **Custom Start Command** to `arq app.worker.WorkerSettings`, leave **Healthcheck Path** empty (the worker serves no HTTP), and set the restart policy to **On Failure**. It builds the same image as the API. Give it the same `DATABASE_URL`, `REDIS_URL`, `ANTHROPIC_API_KEY` and `USDA_API_KEY`.
4. Add the GitHub Actions variable `RAILWAY_WORKER_SERVICE` (the worker's service name) so pushes to `main` deploy it too.

Until `REDIS_URL` is set, the API runs plan jobs in its own process. That works, but a deploy or restart mid-plan loses the job and leaves the plan pending.

Grocery prices come from the BLS API. Plan jobs fetch them at most once a day into the `grocery_prices` table, and fall back to the last saved prices if BLS is down. Set `BLS_API_KEY` ([free](https://data.bls.gov/registrationEngine/)) on the backend and worker: without it the keyless API allows 25 requests a day, which is enough but leaves no headroom. `backend/app/data/bls_prices.json` lists which BLS series each item uses and its package size; its prices are only a seed for before the first fetch. To fetch right away: `cd backend && uv run python scripts/refresh_bls_prices.py`.

Kitchen scans (A1 and A2, one time):
1. Photos are stored in a private Supabase Storage bucket, `kitchen-photos`, which the API creates on the first upload with the Supabase secret key. Nothing to set up in Supabase; the bucket needs no storage policies because only the backend reads it.
2. The worker downloads the photos to send them to Claude, so give the worker service `SUPABASE_URL` and `SUPABASE_SECRET_KEY` too (the API already has them).
3. Photos are only a hand-off from the API to the worker: they're deleted as soon as the read finishes, whether it worked or not. The app re-uploads from the phone for any new scan. An hourly worker job fails scans still pending after an hour (their job was lost) and deletes their photos. Deleting an account deletes any photos left over as well.

Kroger prices (optional, one time):
1. Create an app at [developer.kroger.com](https://developer.kroger.com) (free) with the **Product** API (scope `product.compact`). Production keys work right away for public product and location data.
2. Set `KROGER_CLIENT_ID` and `KROGER_CLIENT_SECRET` on both the backend and the worker. The API uses them for A3's "find your Kroger store" search; the worker uses them for shelf prices.
3. Without them, A3's Kroger search says it isn't set up, and every plan uses receipt and BLS prices.

Prices on a plan come from, in order: the user's receipt (the plan's own scans, then any receipt from the same store in the last 60 days), the Kroger store's regular shelf price (when they picked a Kroger store on A3), the BLS average, then Claude's estimate. When the user's receipts from that store cover at least 3 BLS items, BLS and estimated prices are scaled by how that store compared with the BLS averages (capped at 0.7x to 1.5x), and the plan says so in a note.

Receipt prices are remembered in the `receipt_prices` table. Stores match by chain, not location: "TRADER JOE'S #552" on a receipt and "Trader Joes" typed on A3 are the same store (`app/services/stores.py`). Plans ignore rows older than 60 days, and the worker deletes them nightly at 08:15 UTC (an arq cron job, nothing to set up). Without the worker (no `REDIS_URL`) old rows are still ignored, just not deleted.
