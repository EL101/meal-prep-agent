Preppy Plate is a mobile app that turns fridge photos, receipts, budgets, and calorie/protein goals into priced weekly meal-prep plans

## Screenshots
<img src="docs/plan_step_1.PNG" alt="Plan Step 1" width="190"> <img src="docs/plan_step_2.PNG" alt="Plan Step 2" width="190"> <img src="docs/plan_step_3.PNG" alt="Plan Step 3" width="190"> <img src="docs/plan_step_4.PNG" alt="Plan Step 4" width="190">
<br>
<img src="docs/meal_plan_page.PNG" alt="Meal Plan Page" width="190"> <img src="docs/recipe_page.png" alt="Recipe Page" width="190"> <img src="docs/groceries_page.PNG" alt="Groceries Page" width="190">

Generate meal prep plans based on:
- A picture of your fridge, grocery receipt (most accurate), and/or pantry
- Or generate meal plans without those, and give a budget price

User inputs:
- Inventory: photo of fridge/pantry and/or grocery receipt (confirm uncertain items)
- Weekly budget (added on to what the user has already) + preferred store
- Daily calorie and protein goals
- Cook days, time per session, servings, kitchen equipment (optional with defaults)
- Optional preferences (e.g. low fat, easy to cook, etc.)
- Excluded foods (e.g. allergies, foods the user dislikes, etc.) (enforced by code)
<!-- - Rating for each recipe generated from 1-5 stars based on how well they like it, with an optional input for what they dont like about it. Ratings and explanations will go into consideration for future recipes  -->

Outputs:
- Weekly meal plan + recipes
- Grocery list with prices and estimated total
<!-- - Cooking-session timeline -->
- Editable plan (lock/swap → re-solve)
<!-- - Inventory carried to next week (with expiry) -->

Mobile app tech stack:
- React Native + Expo (frontend)
- Python + FastAPI (backend)
- PostgreSQL + SQLAlchemy + Alembic (database)
- Supabase (auth + image storage + database hosting)
- Anthropic Python SDK (Claude API)
- Railway backend hosting
- Redis + arq (queuing claude jobs)
- Google OR-Tools (optimization)
- USDA FoodData Central (food nutrition facts)
- Open Food Facts (package sizes from barcodes)


How pricing is determined:
- Receipt uploads
- Kroger API (labeled as an estimate)
- BLS regional average (labeled as an estimate)

<!-- Evals:
- Claude only vs. +validation vs. +optimizer
- Measure: budget violations, calorie/protein error, allergen violations, cost per day, food waste, taste ratings -->

## Getting started

**Backend** (Docker)

```bash
cp backend/.env.example backend/.env   # first time: add your Supabase keys
docker compose up -d                   # Postgres + API on http://localhost:8000, with migrations and auto-reload
```

For tests and lint (Python 3.12, [uv](https://docs.astral.sh/uv/)): `cd backend && uv sync && uv run pytest && uv run ruff check . && uv run ruff format --check .`.

Backend layout: `api/` (routes) → `services/` (business logic) → `repositories/` (queries) → `models/` (tables). `schemas/` holds the Pydantic request/response models.

**Mobile** (Node 22, Expo)

```bash
cd mobile
npm install
cp .env.example .env.local           # Supabase, backend URL and Google client IDs
npm run dev                          # dev server + opens the web app; press i (iOS) or a (Android)
```

One-time setup for sign-in providers and deploys: [docs/SETUP.md](docs/SETUP.md).
