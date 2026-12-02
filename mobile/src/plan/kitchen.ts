// A1 (photos) and A2 (check what we found) state for the plan draft. Pure functions only.
import type { InventoryItem, PlanAnswers } from '../lib/plans';
import type { Doubt, PhotoKind, ScanItem } from '../lib/scans';

export const MAX_PHOTOS = 5;

export type KitchenMode = PhotoKind | 'skip';

export type KitchenPhoto = {
  /** Local id, for keys and removing. */
  id: string;
  /** A resized JPEG on the device. */
  uri: string;
  kind: PhotoKind;
};

/** The user's answer for an item Claude wasn't sure about: they have it (as picked or edited),
 * or they don't. Sure items count as had. */
export type ItemAnswer = 'have' | 'dont' | null;

export type KitchenItem = {
  id: string;
  name: string;
  quantity: number | null;
  unit: string | null;
  note: string;
  sure: boolean;
  /** What A2 asks about an unsure item; see `ScanItem.doubt`. */
  doubt?: Doubt | null;
  alternatives?: string[] | null;
  answer: ItemAnswer;
  /** Added by hand on A2. */
  added?: boolean;
  /** Kept from the plan being re-planned. Like added items, no photo on this device backs it. */
  kept?: boolean;
  /** The name the scan read, before any rename, so scanning the photos again doesn't add the
   * same food back beside the edited entry. */
  scannedAs?: string;
};

export type KitchenState = {
  mode: KitchenMode;
  photos: KitchenPhoto[];
  /** The scan for the current photos. A new photo set means a new scan. */
  scan: { id: string; photosKey: string } | null;
  /** The A2 list, once the scan is read. Edits live here. */
  items: KitchenItem[] | null;
  /** While a new scan is read: the items it adds to, rather than replaces (see `scanStarted`). */
  carried: KitchenItem[] | null;
  /** A re-plan's scans: their items are kept on the list, and their receipt prices still count. */
  keptScanIds: string[];
  /** Foods removed on A2 (casefolded), so scanning the same photos again doesn't bring them back. */
  removed: string[];
  /** Started from a plan being re-planned. */
  replan: boolean;
};

export const initialKitchen: KitchenState = {
  mode: 'receipt',
  photos: [],
  scan: null,
  items: null,
  carried: null,
  keptScanIds: [],
  removed: [],
  replan: false,
};

export type KitchenAction =
  | { type: 'kitchenMode'; mode: KitchenMode }
  | { type: 'addPhotos'; photos: KitchenPhoto[] }
  | { type: 'removePhoto'; id: string }
  // `replaces`: the scan id when the upload began. A completion is ignored if another scan
  // started since, or the photos changed, so a slow upload never replaces a newer scan.
  // `keepAll`: photos were added on A2, so the new scan's items join the whole current list,
  // answers and edits included. Otherwise (a new photo set on A1) only the items no photo
  // backs, typed in or kept from a re-plan, stay.
  | { type: 'scanStarted'; scanId: string; photosKey: string; replaces: string | null; keepAll: boolean }
  | { type: 'scanRead'; scanId: string; items: ScanItem[] }
  // `changes`: the option picked for an identity question, or the amount for an amount one.
  | { type: 'answerItem'; id: string; answer: ItemAnswer; changes?: Partial<Pick<KitchenItem, 'name' | 'quantity'>> }
  | { type: 'saveItem'; item: KitchenItem }
  | { type: 'removeItem'; id: string };

/** Identifies a photo set, so going back and forward without changes reuses its scan. */
export function photosKey(photos: KitchenPhoto[]): string {
  return photos.map((p) => `${p.kind}:${p.uri}`).join('|');
}

let nextId = 0;
export function localId(prefix: string): string {
  nextId += 1;
  return `${prefix}-${Date.now().toString(36)}-${nextId}`;
}

export function kitchenReducer(state: KitchenState, action: KitchenAction): KitchenState {
  switch (action.type) {
    case 'kitchenMode':
      return { ...state, mode: action.mode };
    case 'addPhotos': {
      const room = MAX_PHOTOS - state.photos.length;
      if (room <= 0) return state;
      return { ...state, photos: [...state.photos, ...action.photos.slice(0, room)] };
    }
    case 'removePhoto': {
      const photos = state.photos.filter((p) => p.id !== action.id);
      const list = state.items ?? state.carried ?? [];
      // A re-plan with its added photos all removed goes back to the plan's items (and any typed
      // in), so A1 shows them again instead of an empty kitchen.
      if (photos.length === 0 && state.replan) {
        return { ...state, photos, scan: null, items: list.filter((i) => i.kept || i.added), carried: null };
      }
      return { ...state, photos };
    }
    case 'scanStarted': {
      if ((state.scan?.id ?? null) !== action.replaces || photosKey(state.photos) !== action.photosKey) return state;
      const current = state.items ?? state.carried ?? [];
      return {
        ...state,
        scan: { id: action.scanId, photosKey: action.photosKey },
        items: null,
        carried: action.keepAll ? current : current.filter((i) => i.added || i.kept),
        // A new photo set on A1 starts over; adding photos on A2 rescans the ones already read.
        removed: action.keepAll ? state.removed : [],
      };
    }
    case 'scanRead': {
      // Only the first read of the current scan, so edits survive polling and going back.
      if (state.scan?.id !== action.scanId || state.items !== null) return state;
      const carried = state.carried ?? [];
      // A food already on the list keeps its entry, with the user's answer and edits.
      const onList = new Set([...carried.flatMap(itemKeys), ...state.removed]);
      const read: KitchenItem[] = action.items
        .filter((item) => !onList.has(item.name.trim().toLowerCase()))
        .map((item) => ({
          id: localId('item'),
          name: item.name,
          quantity: item.quantity,
          unit: item.unit,
          note: item.note,
          sure: item.sure,
          doubt: item.sure ? null : (item.doubt ?? 'presence'),
          alternatives: item.alternatives ?? null,
          answer: null,
          scannedAs: item.name,
        }));
      return { ...state, items: [...carried, ...read], carried: null };
    }
    case 'answerItem':
      return {
        ...state,
        items: mapItems(state, (i) => (i.id === action.id ? { ...i, ...action.changes, answer: action.answer } : i)),
      };
    case 'saveItem': {
      const items = state.items ?? [];
      const exists = items.some((i) => i.id === action.item.id);
      return {
        ...state,
        items: exists ? items.map((i) => (i.id === action.item.id ? action.item : i)) : [...items, action.item],
      };
    }
    case 'removeItem': {
      const item = state.items?.find((i) => i.id === action.id);
      return {
        ...state,
        items: (state.items ?? []).filter((i) => i.id !== action.id),
        removed: item ? [...state.removed, ...itemKeys(item)] : state.removed,
      };
    }
  }
}

/** The names an item is matched by when a scan is merged in: its name, and the name it was read as. */
function itemKeys(item: KitchenItem): string[] {
  return [item.name, item.scannedAs ?? ''].map((n) => n.trim().toLowerCase()).filter(Boolean);
}

function mapItems(state: KitchenState, fn: (item: KitchenItem) => KitchenItem): KitchenItem[] | null {
  return state.items ? state.items.map(fn) : state.items;
}

/** Claude was sure, the user said they have it, or the user typed it in. */
export function isConfirmed(item: KitchenItem): boolean {
  return item.sure || item.added === true || item.answer === 'have';
}

/** The unsure items A2 still has a question about. */
export function unanswered(items: KitchenItem[]): KitchenItem[] {
  return items.filter((i) => !i.sure && !i.added && i.answer === null);
}

/** True when the plan should use the scan: photos were scanned and A2 has been read. */
export function usesScan(kitchen: KitchenState): boolean {
  return (
    kitchen.mode !== 'skip' &&
    kitchen.items !== null &&
    // Photos added or removed since the scan make its items stale. Items kept from an earlier
    // plan (a re-plan) have no photos on this device, and count until photos are added.
    (kitchen.scan !== null
      ? kitchen.scan.photosKey === photosKey(kitchen.photos)
      : kitchen.photos.length === 0)
  );
}

/** True when A1 is showing the kitchen items kept from the plan being re-planned. */
export function hasKeptItems(kitchen: KitchenState): boolean {
  return kitchen.photos.length === 0 && kitchen.items !== null && usesScan(kitchen);
}

/**
 * A re-plan's kitchen: the items confirmed for the plan, all counted as had, and their scans
 * (for receipt prices). There are no photos on the device; A1 shows the items instead, and
 * photos added on A2 are scanned on top of them.
 */
export function kitchenFromAnswers(answers: Pick<PlanAnswers, 'inventory' | 'scan_ids'>): KitchenState {
  if (answers.inventory.length === 0) return { ...initialKitchen, mode: 'skip' };
  return {
    ...initialKitchen,
    replan: true,
    keptScanIds: answers.scan_ids,
    items: answers.inventory.map((item) => ({
      id: localId('item'),
      name: item.name,
      quantity: item.quantity ?? null,
      unit: item.unit ?? null,
      note: '',
      sure: true,
      answer: 'have' as const,
      kept: true,
    })),
  };
}

/** The request's scan ids: a re-plan's kept scans, and the scan of the current photos. */
export function scanIdsFor(kitchen: KitchenState): string[] {
  if (!usesScan(kitchen)) return [];
  return [...kitchen.keptScanIds, ...(kitchen.scan ? [kitchen.scan.id] : [])].slice(-5);
}

/** The request's inventory: the items the user confirmed on A2. */
export function confirmedInventory(kitchen: KitchenState): InventoryItem[] {
  if (!usesScan(kitchen)) return [];
  const seen = new Set<string>();
  const inventory: InventoryItem[] = [];
  for (const item of kitchen.items ?? []) {
    const name = item.name.trim().slice(0, 100);
    const key = name.toLowerCase();
    if (!name || !isConfirmed(item) || seen.has(key)) continue;
    seen.add(key);
    inventory.push({
      name,
      quantity: item.quantity !== null && item.quantity > 0 ? item.quantity : null,
      unit: item.unit?.trim().slice(0, 32) || null,
    });
  }
  return inventory.slice(0, 200);
}

/** "1.5 lb", "6", "1 bag", or "" when there's no quantity. */
export function formatQuantity(item: Pick<KitchenItem, 'quantity' | 'unit'>): string {
  const unit = item.unit?.trim() ?? '';
  if (item.quantity === null) return unit;
  const amount = Number.isInteger(item.quantity) ? String(item.quantity) : String(Math.round(item.quantity * 100) / 100);
  return unit ? `${amount} ${unit}` : amount;
}

/** The amount one tap of A2's stepper moves to: counts by 1; weights and volumes by a quarter
 * below 1, a half up to 4, then by 1, snapped to that step. */
export function stepQuantity(quantity: number | null, unit: string | null, direction: 1 | -1): number {
  const counted = !unit?.trim();
  const current = quantity ?? (direction > 0 ? 0 : 1);
  // The size of the step depends on where it starts going up and where it ends going down.
  const from = direction > 0 ? current : current - 0.001;
  const step = counted || from >= 4 ? 1 : from >= 1 ? 0.5 : 0.25;
  const next = Math.round((current + direction * step) / step) * step;
  return Math.max(counted ? 1 : 0.25, Math.round(next * 100) / 100);
}

/** A typed quantity: "1.5" or "1,5" as a number, "" as null, anything else undefined (invalid). */
export function parseQuantity(text: string): number | null | undefined {
  const cleaned = text.trim().replace(',', '.');
  if (!cleaned) return null;
  if (!/^\d*\.?\d+$/.test(cleaned)) return undefined;
  const value = Number(cleaned);
  return value > 0 ? value : undefined;
}

const COUNT_WORDS = ['no', 'one', 'two', 'three', 'four', 'five'];

/** "From your grocery receipt and one fridge photo.", or with `withPlan` (a re-plan's kept items
 * plus new photos) "From this week’s plan and your grocery receipt." */
export function scannedFromText(kinds: PhotoKind[], withPlan = false): string {
  const receipts = kinds.filter((k) => k === 'receipt').length;
  const fridge = kinds.length - receipts;
  const parts: string[] = [];
  if (receipts === 1) parts.push('your grocery receipt');
  else if (receipts > 1) parts.push(`${COUNT_WORDS[receipts] ?? receipts} grocery receipts`);
  if (fridge === 1) parts.push(`${receipts ? 'one' : 'your'} fridge photo`);
  else if (fridge > 1) parts.push(`${COUNT_WORDS[fridge] ?? fridge} fridge photos`);
  if (withPlan) parts.unshift('this week’s plan');
  return parts.length ? `From ${parts.join(' and ')}.` : 'Add what’s in your kitchen.';
}
