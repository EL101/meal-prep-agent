// Amounts in the units a cook would use: "6 eggs", "1½ cups", "2 tbsp", "1¼ lb".
// Plans keep grams internally; these turn them into words for the screen.

// Volume in teaspoons and weight in ounces, so an amount can move to a better-sized unit.
const VOLUME: Record<string, number> = { tsp: 1, tbsp: 3, 'fl oz': 6, cup: 48, pint: 96, quart: 192, gallon: 768 };
const WEIGHT: Record<string, number> = { oz: 1, lb: 16 };

const ALIASES: Record<string, string> = {
  teaspoon: 'tsp',
  teaspoons: 'tsp',
  tablespoon: 'tbsp',
  tablespoons: 'tbsp',
  tbs: 'tbsp',
  cups: 'cup',
  c: 'cup',
  ounce: 'oz',
  ounces: 'oz',
  pound: 'lb',
  pounds: 'lb',
  lbs: 'lb',
  gram: 'g',
  grams: 'g',
  kilogram: 'kg',
  kilograms: 'kg',
  kgs: 'kg',
  milliliter: 'ml',
  milliliters: 'ml',
  liter: 'l',
  liters: 'l',
  'fl. oz': 'fl oz',
  'fluid ounce': 'fl oz',
  'fluid ounces': 'fl oz',
  pints: 'pint',
  pt: 'pint',
  quarts: 'quart',
  qt: 'quart',
  gallons: 'gallon',
  gal: 'gallon',
};

// Abbreviations read the same for one or many.
const NO_PLURAL = new Set(['tsp', 'tbsp', 'fl oz', 'oz', 'lb', 'g', 'kg', 'ml', 'l']);

// Words ending in a consonant and "o" that take "es". Most take "s": avocados, tacos.
const ES_PLURALS = new Set(['tomato', 'potato']);

const FRACTIONS: Record<number, string> = { 0.25: '¼', 0.5: '½', 0.75: '¾' };

/** "600 g", or "1.2 kg" from a kilo up. */
export function grams(g: number): string {
  const rounded = Math.round(g);
  if (rounded >= 1000) return `${Math.round(rounded / 100) / 10} kg`;
  return `${rounded} g`;
}

/** A kitchen item's amount on the grocery list: grams in `quantity`, shown in its display unit
 * when the plan has one ("6 eggs", "2 tbsp"). */
export function kitchenAmount(item: {
  quantity: number;
  display_unit?: string | null;
  display_grams_per_unit?: number | null;
}): string {
  return ingredientAmount({ grams: item.quantity, unit: item.display_unit, grams_per_unit: item.display_grams_per_unit });
}

/** A recipe ingredient's batch amount, e.g. "6 eggs". Grams when it has no everyday unit. */
export function ingredientAmount(ing: { grams: number; unit?: string | null; grams_per_unit?: number | null }): string {
  const per = ing.grams_per_unit ?? 0;
  // A null unit means grams; "" is a count with no unit ("6" eggs, as the user typed it).
  if (ing.unit == null || !(per > 0)) return grams(ing.grams);
  return everydayAmount(ing.grams / per, ing.unit);
}

/** `quantity` of `unit`, rounded to what a cook can measure. "" as the unit means a count. */
export function everydayAmount(quantity: number, unit: string): string {
  const trimmed = unit.trim();
  const key = normalize(trimmed);
  if (key === 'g') return grams(quantity);
  if (key === 'kg') return grams(quantity * 1000);
  if (key === 'ml' || key === 'l') {
    const ml = Math.round(key === 'l' ? quantity * 1000 : quantity);
    return ml >= 1000 ? `${Math.round(ml / 100) / 10} l` : `${ml} ml`;
  }
  if (key in VOLUME) return volume(quantity * VOLUME[key]);
  if (key in WEIGHT) return weight(quantity * WEIGHT[key]);
  // A count of something: eggs, cloves, cans, or the user's own unit like "bag".
  const amount = roundTo(quantity, quantity < 1 ? 0.25 : quantity < 10 ? 0.5 : 1);
  return withUnit(amount, trimmed);
}

// The unit is picked after rounding, so 2.9 tsp reads "1 tbsp", not "3 tsp".
function volume(tsp: number): string {
  const inTsp = roundTo(tsp, 0.25);
  if (inTsp < 3) return withUnit(inTsp, 'tsp');
  const inTbsp = roundTo(tsp / 3, 0.5);
  if (inTbsp < 4) return withUnit(inTbsp, 'tbsp'); // ¼ cup and up reads as cups
  return withUnit(roundTo(tsp / 48, 0.25), 'cup');
}

function weight(oz: number): string {
  const inOz = Math.max(1, Math.round(oz));
  if (inOz < 16) return withUnit(inOz, 'oz');
  return withUnit(roundTo(oz / 16, 0.25), 'lb');
}

/** To the nearest step, never below one step (a pinch still shows as ¼ tsp). */
function roundTo(n: number, step: number): number {
  return Math.max(step, Math.round(n / step) * step);
}

function withUnit(amount: number, unit: string): string {
  const number = formatFraction(amount);
  if (!unit) return number;
  const one = singular(unit);
  return `${number} ${amount > 1 ? plural(one) : one}`;
}

/** 1.5 as "1½", 0.25 as "¼". Other decimals stay as decimals. */
function formatFraction(n: number): string {
  const whole = Math.floor(n);
  const rest = Math.round((n - whole) * 100) / 100;
  if (rest === 0) return String(whole);
  const glyph = FRACTIONS[rest];
  if (!glyph) return String(Math.round(n * 100) / 100);
  return whole > 0 ? `${whole}${glyph}` : glyph;
}

function normalize(unit: string): string {
  const lower = unit.toLowerCase().replace(/\.$/, '');
  return ALIASES[lower] ?? lower;
}

/** "egg" → "eggs", "can of beans" → "cans of beans", "cup" → "cups"; abbreviations stay. */
function plural(unit: string): string {
  if (NO_PLURAL.has(normalize(unit))) return unit;
  const of = unit.indexOf(' of ');
  if (of > 0) return plural(unit.slice(0, of)) + unit.slice(of);
  if (/(s|x|z|ch|sh)$/i.test(unit) || ES_PLURALS.has(unit.toLowerCase())) return `${unit}es`;
  if (/[^aeiou]y$/i.test(unit)) return `${unit.slice(0, -1)}ies`;
  if (/(leaf|loaf)$/i.test(unit)) return `${unit.slice(0, -1)}ves`;
  return `${unit}s`;
}

/** A unit the user typed in the plural, back to one: "bags" → "bag", "boxes" → "box". */
function singular(unit: string): string {
  if (NO_PLURAL.has(normalize(unit))) return unit;
  const of = unit.indexOf(' of ');
  if (of > 0) return singular(unit.slice(0, of)) + unit.slice(of);
  const lower = unit.toLowerCase();
  if (/[^aeiou]ies$/.test(lower)) return `${unit.slice(0, -3)}y`;
  if (/(leaves|loaves)$/.test(lower)) return `${unit.slice(0, -3)}f`;
  if (/(x|z|ch|sh|ss)es$/.test(lower) || ES_PLURALS.has(lower.slice(0, -2))) return unit.slice(0, -2);
  // "glass", "bus" and "s"-ending abbreviations stay.
  if (/[^su]s$/.test(lower) && lower.length > 3) return unit.slice(0, -1);
  return unit;
}
