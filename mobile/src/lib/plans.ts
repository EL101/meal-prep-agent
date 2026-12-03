// Plan endpoints. Types mirror backend/app/schemas/plan.py.
import { apiFetch } from './api';

export type Weekday = 'sun' | 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat';

export type Equipment =
  | 'oven'
  | 'stovetop'
  | 'microwave'
  | 'rice_cooker'
  | 'air_fryer'
  | 'slow_cooker'
  | 'blender';

export type Store = {
  name: string;
  kroger_location_id?: string | null;
};

export type InventoryItem = {
  name: string;
  quantity?: number | null;
  unit?: string | null;
};

/** The A3 and A4 answers. The next plan prefills from these. */
export type PlanInputs = {
  budget_cents: number;
  store: Store;
  daily_kcal: number;
  daily_protein_g: number;
  cook_days: Weekday[];
  meals_per_day: number;
  session_minutes: number;
  equipment: Equipment[];
  preferences: string;
  restricted_ingredients: string[];
};

/** Every answer from A1 to A4: what a plan was made from. */
export type PlanAnswers = PlanInputs & {
  /** What's already in the kitchen: the items confirmed on A2. */
  inventory: InventoryItem[];
  /** The kitchen scans those came from, for receipt prices. */
  scan_ids: string[];
};

export type PlanRequest = PlanAnswers & {
  /** IANA time zone; sets which Sunday-to-Saturday week the plan is for. */
  tz: string;
};

export type PlanStatus = 'pending' | 'ready' | 'failed';

/** One ingredient of a saved recipe, in raw grams. */
export type RecipeIngredient = {
  name: string;
  grams_per_serving: number;
  /** For the whole batch. */
  grams: number;
  /** The everyday unit it's shown in ("egg", "cup", "tbsp"), and grams in one. Missing on
   * plans made before units, which show grams. */
  unit?: string;
  grams_per_unit?: number;
};

export type Recipe = {
  id: string;
  name: string;
  cook_day: string;
  batch_servings: number;
  kcal_per_serving: number;
  protein_g_per_serving: number;
  active_minutes: number;
  needs_freezing: boolean;
  ingredients: RecipeIngredient[];
  steps: string[];
};

export type PlannedMeal = {
  id: string;
  date: string;
  meal_number: number;
  recipe_id: string;
  portion: number;
  locked: boolean;
  freeze: boolean;
};

export type GroceryItem = {
  id: string;
  name: string;
  category: string;
  quantity: number;
  unit: string;
  price_cents: number;
  price_source: string;
  in_kitchen: boolean;
  /** In-kitchen items: quantity is grams, shown in this unit ("" for a plain count). Null on
   * plans made before display units, which show grams. */
  display_unit?: string | null;
  display_grams_per_unit?: number | null;
};

export type Plan = {
  id: string;
  status: PlanStatus;
  week_start: string;
  budget_cents: number;
  est_total_cents: number | null;
  avg_kcal: number | null;
  avg_protein_g: number | null;
  error: string | null;
  notes: string[];
  created_at: string;
  /** The store the grocery prices are for. */
  store_name: string | null;
  /** The plan this one re-planned, if any. */
  replan_of_id: string | null;
  /** The answers it was made from; Re-plan opens the flow with them. */
  inputs: PlanAnswers;
  recipes: Recipe[];
  meals: PlannedMeal[];
  grocery_items: GroceryItem[];
};

export type PlanDefaults = {
  /** Null until the user's first plan. */
  inputs: PlanInputs | null;
};

export const getPlanDefaults = () => apiFetch<PlanDefaults>('/plans/defaults');

/** Starts a plan; it comes back pending. Poll `getPlan` until it isn't. */
export const createPlan = (body: PlanRequest) =>
  apiFetch<Plan>('/plans', { method: 'POST', body: JSON.stringify(body) });

export const getPlan = (id: string, signal?: AbortSignal) =>
  apiFetch<Plan>(`/plans/${encodeURIComponent(id)}`, { signal });

/** The latest ready plan whose week hasn't ended. 404 (ApiError) when there's none. */
export const getCurrentPlan = (tz: string) =>
  apiFetch<Plan>(`/plans/current?tz=${encodeURIComponent(tz)}`);

export type Quota = {
  used: number;
  /** Null for accounts with no weekly limit, which can also re-plan. */
  limit: number | null;
  remaining: number | null;
  /** When the next week's plan opens. */
  resets_at: string;
};

export const getQuota = (tz: string) => apiFetch<Quota>(`/plans/quota?tz=${encodeURIComponent(tz)}`);

const mealPath = (planId: string, mealId: string) =>
  `/plans/${encodeURIComponent(planId)}/meals/${encodeURIComponent(mealId)}`;

export const setMealLocked = (planId: string, mealId: string, locked: boolean) =>
  apiFetch<PlannedMeal>(mealPath(planId, mealId), {
    method: 'PATCH',
    body: JSON.stringify({ locked }),
  });

/**
 * A new plan for the same week that keeps the locked meals (unlimited accounts), from `answers`
 * (or the plan's own answers when left out). Comes back pending.
 */
export const replanPlan = (planId: string, tz: string, answers?: PlanAnswers) =>
  apiFetch<Plan>(`/plans/${encodeURIComponent(planId)}/replan`, {
    method: 'POST',
    body: JSON.stringify(answers ? { tz, answers } : { tz }),
  });

/** A recipe offered as a swap for a meal: another dish of this plan, or one from an earlier plan. */
export type PastRecipe = {
  id: string;
  name: string;
  kcal_per_serving: number;
  protein_g_per_serving: number;
  active_minutes: number;
  /** The week of the plan it was last in. */
  week_start: string;
  /** One of this plan's own dishes (listed first). */
  in_this_plan: boolean;
  /** Why it can't replace this meal, or [] when it can. Going over budget doesn't block a swap. */
  problems: string[];
};

export const getPastRecipes = (planId: string, mealId: string, signal?: AbortSignal) =>
  apiFetch<PastRecipe[]>(`${mealPath(planId, mealId)}/past-recipes`, { signal });

/**
 * Swaps the meal's dish for a past recipe in every unlocked meal of its batch, and re-prices
 * the week, over budget if need be (the plan's notes then say by how much). Returns the updated
 * plan. A 422 (ApiError) says why the recipe doesn't fit, with every reason in
 * `body.detail.reasons`; the plan is then unchanged. Doesn't use the weekly quota.
 */
export const swapMeal = (planId: string, mealId: string, recipeId: string) =>
  apiFetch<Plan>(`${mealPath(planId, mealId)}/swap`, {
    method: 'POST',
    body: JSON.stringify({ recipe_id: recipeId }),
  });

/** The device's IANA time zone, or UTC if the runtime can't say. */
export function deviceTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}
