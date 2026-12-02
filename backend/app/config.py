import uuid
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/mealprep"

    # Supabase project URL, e.g. https://abcd1234.supabase.co
    supabase_url: str = ""
    # Supabase secret key (sb_secret_...), used to delete a user's Supabase account.
    # Server-only: never ship it to the app.
    supabase_secret_key: str = ""
    # The `aud` claim Supabase puts on signed-in users' access tokens.
    supabase_jwt_audience: str = "authenticated"

    # Browser origins allowed to call the API (the Expo web build). Native apps don't send an
    # Origin, so they aren't affected. Set as a JSON list, e.g. CORS_ORIGINS='["https://app.example"]'.
    cors_origins: list[str] = ["http://localhost:8081"]

    # Meal plans each account may make for any one week (Sunday to Saturday).
    plans_per_week: int = 1
    # Accounts with no weekly plan limit, as a JSON list of user ids,
    # e.g. UNLIMITED_PLAN_USER_IDS='["9b2f..."]'.
    unlimited_plan_user_ids: list[uuid.UUID] = []

    # Plan generation (the arq worker). Without REDIS_URL, the API runs plan jobs in its own
    # process, which is fine for local dev but loses jobs on restart.
    redis_url: str = ""
    anthropic_api_key: str = ""
    # Writes the recipes and reads kitchen photos.
    anthropic_model: str = "claude-opus-5-5"
    # Lookup work: reading the request's never-include list and kitchen items, and matching
    # ingredients to USDA entries.
    anthropic_fast_model: str = "claude-haiku-5-5"
    # USDA FoodData Central key (https://fdc.nal.usda.gov/api-key-signup). Without one,
    # nutrition comes from Claude's per-ingredient estimates.
    usda_api_key: str = ""
    # Seconds the fast model may spend in all matching a plan's new ingredients to USDA
    # entries, across its drafts. Past that, new ingredients use Claude's estimates.
    usda_match_seconds: int = 60
    # BLS API key (free: https://data.bls.gov/registrationEngine/). Optional: without it the
    # daily price refresh uses the keyless API, limited to 25 requests a day.
    bls_api_key: str = ""
    # Share of the budget the solver aims to spend, so price drift or tax can't push the real
    # bill over. The budget itself is never exceeded.
    budget_safety_margin: float = 0.95
    # Times a plan that doesn't fit goes back to Claude for cheaper or better-fitting dishes.
    plan_max_retries: int = 2
    # Seconds a plan job may run before it is marked failed. Keep it under the worker's
    # job_timeout (300) so the job records the failure instead of being cancelled.
    plan_deadline_seconds: int = 240

    # Kitchen scans (A1, A2). Photos go to this private Supabase Storage bucket, which the API
    # creates on first upload. Claude reads them in a job like plans, with its own deadline.
    kitchen_photos_bucket: str = "kitchen-photos"
    scan_deadline_seconds: int = 150

    # Kroger API (https://developer.kroger.com, free), for live prices at Kroger stores.
    # Without these, every store uses receipt and BLS prices.
    kroger_client_id: str = ""
    kroger_client_secret: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
