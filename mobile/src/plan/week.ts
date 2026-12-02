// Pure helpers for the week view (A5), grocery list (A6) and recipe screens. No React here.
import type { GroceryItem, Plan, PlannedMeal, Recipe } from '../lib/plans';

const WEEKDAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** A plan date ("2026-12-01") as a local calendar date, so no time zone shifts it a day. */
export function parseDay(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(day: Date, n: number): Date {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate() + n);
}

/** "Monday" */
export const weekdayName = (day: Date) => WEEKDAY_NAMES[day.getDay()];

/** "Dec 1" */
export const monthDay = (day: Date) => `${MONTHS[day.getMonth()]} ${day.getDate()}`;

/** "Sun, Dec 7" */
export const shortDate = (day: Date) => `${WEEKDAY_NAMES[day.getDay()].slice(0, 3)}, ${monthDay(day)}`;

/** "Nov 30 to Dec 6", from the first and last day with meals. */
export function weekRange(plan: Plan): string {
  const days = plan.meals.map((m) => m.date).sort();
  if (days.length === 0) {
    const start = parseDay(plan.week_start);
    return `${monthDay(start)} to ${monthDay(addDays(start, 6))}`;
  }
  return `${monthDay(parseDay(days[0]))} to ${monthDay(parseDay(days[days.length - 1]))}`;
}

/** The Sunday the following week's plan starts on. */
export const nextPlanDay = (plan: Plan) => addDays(parseDay(plan.week_start), 7);

export type DayMeals = { date: string; day: Date; meals: PlannedMeal[] };

/** Meals grouped by day, in date and meal-number order. */
export function mealsByDay(meals: PlannedMeal[]): DayMeals[] {
  const groups = new Map<string, PlannedMeal[]>();
  for (const meal of [...meals].sort((a, b) => a.date.localeCompare(b.date) || a.meal_number - b.meal_number)) {
    const list = groups.get(meal.date) ?? [];
    list.push(meal);
    groups.set(meal.date, list);
  }
  return [...groups].map(([date, list]) => ({ date, day: parseDay(date), meals: list }));
}

/** Calories and protein for what's eaten at one meal (its portion of the recipe). */
export function mealNutrition(meal: PlannedMeal, recipe: Recipe | undefined) {
  if (!recipe) return null;
  return {
    kcal: Math.round(recipe.kcal_per_serving * meal.portion),
    protein: Math.round(recipe.protein_g_per_serving * meal.portion),
  };
}

/** "1.5 servings", or null for a plain one-serving meal. */
export function portionText(portion: number): string | null {
  if (portion === 1) return null;
  return `${formatAmount(portion)} servings`;
}

function formatAmount(n: number): string {
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100);
}

/** "$54.52", or "$60" for whole dollars. */
export function dollars(cents: number): string {
  const sign = cents < 0 ? '-' : '';
  const abs = Math.abs(cents);
  const whole = String(Math.floor(abs / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const rest = abs % 100;
  return `${sign}$${whole}${rest === 0 ? '' : `.${String(rest).padStart(2, '0')}`}`;
}

/** "600 g", or "1.2 kg" from a kilo up. */
export function grams(g: number): string {
  const rounded = Math.round(g);
  if (rounded >= 1000) return `${Math.round(rounded / 100) / 10} kg`;
  return `${rounded} g`;
}

// Grocery sections in store-walk order, as the backend names them.
const CATEGORIES: { key: string; label: string }[] = [
  { key: 'produce', label: 'Produce' },
  { key: 'meat', label: 'Meat' },
  { key: 'dairy_and_eggs', label: 'Dairy and eggs' },
  { key: 'pantry_and_frozen', label: 'Pantry and frozen' },
];

export type GrocerySection = { key: string; label: string; items: GroceryItem[] };

/** Items to buy, by category. Unknown categories go last under their own name. */
export function grocerySections(items: GroceryItem[]): GrocerySection[] {
  const toBuy = items.filter((i) => !i.in_kitchen);
  const known = CATEGORIES.map((c) => ({ ...c, items: toBuy.filter((i) => i.category === c.key) }));
  const others = [...new Set(toBuy.map((i) => i.category))]
    .filter((key) => !CATEGORIES.some((c) => c.key === key))
    .map((key) => ({
      key,
      label: key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' '),
      items: toBuy.filter((i) => i.category === key),
    }));
  return [...known, ...others]
    .map((s) => ({ ...s, items: [...s.items].sort((a, b) => a.name.localeCompare(b.name)) }))
    .filter((s) => s.items.length > 0);
}

/** "2 × 1 lb" for packages to buy; "300 g" for what's already in the kitchen. */
export function groceryAmount(item: GroceryItem): string {
  if (item.unit === 'g') return grams(item.quantity);
  if (item.quantity === 1) return item.unit;
  return `${formatAmount(item.quantity)} × ${item.unit}`;
}

/** The line under the total, saying which prices are estimates. */
export function priceNote(items: GroceryItem[], storeName: string | null): string {
  const toBuy = items.filter((i) => !i.in_kitchen);
  if (toBuy.length > 0 && toBuy.every((i) => i.price_source === 'receipt')) {
    return 'Prices are from your receipts and may change in store.';
  }
  // Receipt prices win, then Kroger shelf prices, then average US prices (BLS or Claude).
  const sources = new Set(toBuy.map((i) => i.price_source));
  const parts: string[] = [];
  if (sources.has('receipt')) parts.push('your receipts');
  if (sources.has('kroger')) parts.push(`${storeName ?? 'Kroger'} shelf prices`);
  if (sources.has('bls') || sources.has('estimate') || parts.length === 0) parts.push('average US prices');
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0];
  return `Prices are estimates from ${list} and may change in store.`;
}
