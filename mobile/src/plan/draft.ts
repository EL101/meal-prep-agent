// The plan flow's answers (A1 kitchen photos, A2 checked items, A3 budget and goals, A4 how you
// cook) as one draft, so going back and forth between steps keeps everything. Pure functions
// only; usePlanDraft.tsx holds the state.
import type { Equipment, Plan, PlanAnswers, PlanInputs, PlanRequest, Weekday } from '../lib/plans';
import {
  confirmedInventory,
  initialKitchen,
  kitchenFromAnswers,
  kitchenReducer,
  usesScan,
  type KitchenAction,
  type KitchenState,
} from './kitchen';

export const WEEKDAYS: { day: Weekday; letter: string; name: string }[] = [
  { day: 'sun', letter: 'S', name: 'Sunday' },
  { day: 'mon', letter: 'M', name: 'Monday' },
  { day: 'tue', letter: 'T', name: 'Tuesday' },
  { day: 'wed', letter: 'W', name: 'Wednesday' },
  { day: 'thu', letter: 'T', name: 'Thursday' },
  { day: 'fri', letter: 'F', name: 'Friday' },
  { day: 'sat', letter: 'S', name: 'Saturday' },
];

export const EQUIPMENT: { value: Equipment; label: string }[] = [
  { value: 'oven', label: 'Oven' },
  { value: 'stovetop', label: 'Stovetop' },
  { value: 'microwave', label: 'Microwave' },
  { value: 'rice_cooker', label: 'Rice cooker' },
  { value: 'air_fryer', label: 'Air fryer' },
  { value: 'slow_cooker', label: 'Slow cooker' },
  { value: 'blender', label: 'Blender' },
];

// Limits match PlanInputs in backend/app/schemas/plan.py.
export const LIMITS = {
  budgetDollars: { min: 10, max: 500, step: 5 },
  kcal: { min: 1000, max: 5000 },
  protein: { min: 0, max: 400 },
  mealsPerDay: { min: 1, max: 6 },
  sessionMinutes: { min: 15, max: 180, step: 15 },
  preferences: 500,
  restricted: { count: 50, length: 60 },
} as const;

// Cooked food keeps about 4 days in the fridge; past that the plan freezes portions.
const FRIDGE_DAYS = 4;

export type PlanDraft = {
  /**
   * 'loading' until GET /plans/defaults answers (or fails), or for a re-plan until its plan
   * arrives; the screens wait for it. 'failed': the re-plan's plan couldn't load.
   */
  status: 'loading' | 'ready' | 'failed';
  // Number fields stay as typed text so a half-typed value survives going back.
  budget: string;
  storeName: string;
  krogerLocationId: string | null;
  kcal: string;
  protein: string;
  cookDays: Weekday[];
  mealsPerDay: number;
  sessionMinutes: number;
  equipment: Equipment[];
  preferences: string;
  restricted: string[];
  /** A1 and A2: photos, their scan, and the checked items. Only a re-plan prefills these. */
  kitchen: KitchenState;
  /** The plan being re-planned: the flow opened from its Re-plan button, with its answers. */
  replanOf: string | null;
};

/** Used for a first plan, when there's no last plan to prefill from. */
export const FIRST_PLAN_INPUTS: PlanInputs = {
  budget_cents: 6000,
  store: { name: '' },
  daily_kcal: 2200,
  daily_protein_g: 160,
  cook_days: ['sun', 'wed'],
  meals_per_day: 3,
  session_minutes: 90,
  equipment: ['oven', 'stovetop', 'microwave', 'rice_cooker'],
  preferences: '',
  restricted_ingredients: [],
};

export function centsToDollarText(cents: number): string {
  return cents % 100 === 0 ? String(cents / 100) : (cents / 100).toFixed(2);
}

export function draftFromInputs(inputs: PlanInputs): PlanDraft {
  const order = WEEKDAYS.map((w) => w.day);
  return {
    status: 'ready',
    budget: centsToDollarText(inputs.budget_cents),
    storeName: inputs.store.name,
    krogerLocationId: inputs.store.kroger_location_id ?? null,
    kcal: String(inputs.daily_kcal),
    protein: String(inputs.daily_protein_g),
    cookDays: [...inputs.cook_days].sort((a, b) => order.indexOf(a) - order.indexOf(b)),
    mealsPerDay: clamp(inputs.meals_per_day, LIMITS.mealsPerDay.min, LIMITS.mealsPerDay.max),
    sessionMinutes: clamp(
      Math.round(inputs.session_minutes / 15) * 15,
      LIMITS.sessionMinutes.min,
      LIMITS.sessionMinutes.max,
    ),
    equipment: [...inputs.equipment],
    preferences: inputs.preferences,
    restricted: [...inputs.restricted_ingredients],
    kitchen: initialKitchen,
    replanOf: null,
  };
}

/** A re-plan's draft: every answer the plan was made from, kitchen items included. */
export function draftFromPlan(plan: Pick<Plan, 'id' | 'inputs'>): PlanDraft {
  return {
    ...draftFromInputs(plan.inputs),
    kitchen: kitchenFromAnswers(plan.inputs),
    replanOf: plan.id,
  };
}

export const initialDraft: PlanDraft = { ...draftFromInputs(FIRST_PLAN_INPUTS), status: 'loading' };

export type DraftAction =
  /** Defaults arrived (null: no last plan, or they couldn't load). */
  | { type: 'loaded'; inputs: PlanInputs | null }
  /** Re-plan: the plan being re-planned arrived. */
  | { type: 'loadedPlan'; plan: Pick<Plan, 'id' | 'inputs'> }
  /** Re-plan: the plan being re-planned couldn't load. */
  | { type: 'loadFailed' }
  /** Loading again, after a failed load. */
  | { type: 'reload' }
  | {
      type: 'set';
      patch: Partial<
        Pick<
          PlanDraft,
          'budget' | 'storeName' | 'kcal' | 'protein' | 'mealsPerDay' | 'sessionMinutes' | 'preferences'
        >
      >;
    }
  | { type: 'stepBudget'; direction: 1 | -1 }
  | { type: 'toggleCookDay'; day: Weekday }
  | { type: 'toggleEquipment'; value: Equipment }
  | { type: 'addRestricted'; name: string }
  | { type: 'removeRestricted'; name: string }
  /** A3's Kroger store picker: the store's name and its location id, for Kroger prices. */
  | { type: 'pickKrogerStore'; name: string; locationId: string }
  | KitchenAction;

export function draftReducer(draft: PlanDraft, action: DraftAction): PlanDraft {
  switch (action.type) {
    case 'loaded':
      // Only the first answer counts, and never over answers already being edited.
      if (draft.status !== 'loading') return draft;
      // A1 can add photos before defaults arrive; keep them.
      return { ...draftFromInputs(action.inputs ?? FIRST_PLAN_INPUTS), kitchen: draft.kitchen };
    case 'loadedPlan': {
      if (draft.status !== 'loading') return draft;
      const next = draftFromPlan(action.plan);
      // A kitchen changed on A1 before the plan arrived (photos added, or Skip) is the
      // user's answer; only an untouched one takes the plan's kept items.
      const answered = draft.kitchen.mode === 'skip' || draft.kitchen.photos.length > 0;
      return answered ? { ...next, kitchen: draft.kitchen } : next;
    }
    case 'loadFailed':
      return draft.status === 'loading' ? { ...draft, status: 'failed' } : draft;
    case 'reload':
      return draft.status === 'failed' ? { ...draft, status: 'loading' } : draft;
    case 'set':
      if (action.patch.storeName !== undefined && action.patch.storeName !== draft.storeName) {
        // A Kroger location id belongs to the store it was picked with.
        return { ...draft, ...action.patch, krogerLocationId: null };
      }
      return { ...draft, ...action.patch };
    case 'stepBudget': {
      const { min, max, step } = LIMITS.budgetDollars;
      const current = parseMoney(draft.budget);
      const base = current ?? FIRST_PLAN_INPUTS.budget_cents / 100;
      // Step to the next multiple of $5 in that direction, so $62 goes to $65 or $60.
      const next =
        action.direction > 0 ? Math.floor(base / step) * step + step : Math.ceil(base / step) * step - step;
      return { ...draft, budget: String(clamp(next, min, max)) };
    }
    case 'toggleCookDay': {
      const has = draft.cookDays.includes(action.day);
      const order = WEEKDAYS.map((w) => w.day);
      const cookDays = has
        ? draft.cookDays.filter((d) => d !== action.day)
        : [...draft.cookDays, action.day].sort((a, b) => order.indexOf(a) - order.indexOf(b));
      return { ...draft, cookDays };
    }
    case 'toggleEquipment': {
      const has = draft.equipment.includes(action.value);
      return {
        ...draft,
        equipment: has
          ? draft.equipment.filter((e) => e !== action.value)
          : [...draft.equipment, action.value],
      };
    }
    case 'addRestricted': {
      const name = normalizeFood(action.name);
      if (!name || draft.restricted.includes(name) || draft.restricted.length >= LIMITS.restricted.count) {
        return draft;
      }
      return { ...draft, restricted: [...draft.restricted, name.slice(0, LIMITS.restricted.length)] };
    }
    case 'removeRestricted':
      return { ...draft, restricted: draft.restricted.filter((r) => r !== action.name) };
    case 'pickKrogerStore':
      return { ...draft, storeName: action.name.slice(0, 100), krogerLocationId: action.locationId };
    default:
      return { ...draft, kitchen: kitchenReducer(draft.kitchen, action) };
  }
}

/** Same normalizing the backend does: trimmed, single spaces, lower case. */
export function normalizeFood(name: string): string {
  return name.split(/\s+/).filter(Boolean).join(' ').toLowerCase();
}

/** "$60" or "60.50" as dollars, or null when it isn't a number. */
export function parseMoney(text: string): number | null {
  const cleaned = text.replace(/[$,\s]/g, '');
  if (!/^\d+(\.\d{0,2})?$/.test(cleaned)) return null;
  return Number(cleaned);
}

export function parseWhole(text: string): number | null {
  const cleaned = text.replace(/[,\s]/g, '');
  if (!/^\d+$/.test(cleaned)) return null;
  return Number(cleaned);
}

export type BudgetErrors = Partial<Record<'budget' | 'store' | 'kcal' | 'protein', string>>;

export function budgetErrors(draft: PlanDraft): BudgetErrors {
  const errors: BudgetErrors = {};
  const budget = parseMoney(draft.budget);
  const { min, max } = LIMITS.budgetDollars;
  if (budget === null || budget < min || budget > max) {
    errors.budget = `Pick a budget from $${min} to $${max}.`;
  }
  if (!draft.storeName.trim()) errors.store = 'Add the store you shop at.';
  const kcal = parseWhole(draft.kcal);
  if (kcal === null || kcal < LIMITS.kcal.min || kcal > LIMITS.kcal.max) {
    errors.kcal = `Calories go from ${formatNumber(LIMITS.kcal.min)} to ${formatNumber(LIMITS.kcal.max)}.`;
  }
  const protein = parseWhole(draft.protein);
  if (protein === null || protein < LIMITS.protein.min || protein > LIMITS.protein.max) {
    errors.protein = `Protein goes from ${LIMITS.protein.min} to ${LIMITS.protein.max} g.`;
  }
  return errors;
}

export type CookErrors = Partial<Record<'cookDays', string>>;

export function cookErrors(draft: PlanDraft): CookErrors {
  const errors: CookErrors = {};
  if (draft.cookDays.length === 0) errors.cookDays = 'Pick at least one cook day.';
  return errors;
}

/** The request body. Only call once budgetErrors and cookErrors are empty. */
export function toPlanRequest(draft: PlanDraft, tz: string): PlanRequest {
  const store = draft.krogerLocationId
    ? { name: draft.storeName.trim(), kroger_location_id: draft.krogerLocationId }
    : { name: draft.storeName.trim() };
  return {
    budget_cents: Math.round((parseMoney(draft.budget) ?? 0) * 100),
    store,
    daily_kcal: parseWhole(draft.kcal) ?? 0,
    daily_protein_g: parseWhole(draft.protein) ?? 0,
    cook_days: draft.cookDays,
    meals_per_day: draft.mealsPerDay,
    session_minutes: draft.sessionMinutes,
    equipment: draft.equipment,
    preferences: draft.preferences.trim(),
    restricted_ingredients: draft.restricted,
    // The items checked on A2, and their scan so the plan can use receipt prices.
    inventory: confirmedInventory(draft.kitchen),
    scan_ids: usesScan(draft.kitchen) && draft.kitchen.scan ? [draft.kitchen.scan.id] : [],
    tz,
  };
}

/** Share of calories from protein, as a whole percent, or null if either is missing. */
export function proteinShare(draft: PlanDraft): number | null {
  const kcal = parseWhole(draft.kcal);
  const protein = parseWhole(draft.protein);
  if (!kcal || protein === null) return null;
  return Math.round(((protein * 4) / kcal) * 100);
}

/** "1 hr 30 min", "45 min", "3 hr". */
export function formatMinutes(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} hr` : `${h} hr ${m} min`;
}

export function formatNumber(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

/**
 * One line under the cook days, e.g. "Sunday and Wednesday, so food stays fresh." Each cook day
 * cooks until the next one, and a stretch over 4 days means some portions get frozen.
 */
export function cookDaysSummary(days: Weekday[]): string {
  if (days.length === 0) return 'Pick the days you’ll cook.';
  const order = WEEKDAYS.map((w) => w.day);
  const indexes = days.map((d) => order.indexOf(d)).sort((a, b) => a - b);
  const names = indexes.map((i) => WEEKDAYS[i].name);
  const list =
    names.length === 7
      ? 'Every day'
      : names.length <= 2
        ? names.join(' and ')
        : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;

  let longest = 0;
  let longestFrom = indexes[0];
  indexes.forEach((day, i) => {
    const next = i + 1 < indexes.length ? indexes[i + 1] : indexes[0] + 7;
    if (next - day > longest) {
      longest = next - day;
      longestFrom = day;
    }
  });
  if (longest <= FRIDGE_DAYS) return `${list}, so food stays fresh.`;
  if (indexes.length === 1) return `${list} only, so some portions go in the freezer.`;
  return `${list}. ${WEEKDAYS[longestFrom].name}’s cooking lasts ${longest} days, so some portions go in the freezer.`;
}

function clamp(n: number, min: number, max: number) {
  return Math.min(max, Math.max(min, n));
}
