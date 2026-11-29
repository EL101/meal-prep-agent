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

export type PlanRequest = PlanInputs & {
  inventory: InventoryItem[];
  /** IANA time zone; sets which Sunday-to-Saturday week the plan is for. */
  tz: string;
};

export type PlanStatus = 'pending' | 'ready' | 'failed';

export type Recipe = {
  id: string;
  name: string;
  cook_day: string;
  batch_servings: number;
  kcal_per_serving: number;
  protein_g_per_serving: number;
  active_minutes: number;
  needs_freezing: boolean;
  ingredients: Record<string, unknown>[];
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

/** The device's IANA time zone, or UTC if the runtime can't say. */
export function deviceTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}
