// Kitchen scan and store endpoints. Types mirror backend/app/schemas/scan.py.
import { Platform } from 'react-native';

import { apiFetch } from './api';

export type PhotoKind = 'receipt' | 'fridge';

export type ScanStatus = 'pending' | 'ready' | 'failed';

/** One thing Claude found. `sure: false` items go in A2's "Not sure about these". */
export type ScanItem = {
  name: string;
  quantity: number | null;
  unit: string | null;
  sure: boolean;
  note: string;
  /** The kind of photo it was found in. */
  source: PhotoKind;
  /** What the receipt says was paid for the line. */
  price_cents: number | null;
};

export type Scan = {
  id: string;
  status: ScanStatus;
  photos: { kind: PhotoKind }[];
  items: ScanItem[];
  store_name: string | null;
  error: string | null;
  created_at: string;
};

export type ScanUpload = { uri: string; kind: PhotoKind };

/** Uploads A1's photos. The scan comes back pending; poll `getScan` until it isn't. */
export async function createScan(photos: ScanUpload[]): Promise<Scan> {
  const form = new FormData();
  for (const [i, photo] of photos.entries()) {
    const name = `photo-${i + 1}.jpg`;
    if (Platform.OS === 'web') {
      // Web picks are blob: or data: URIs; FormData there needs the bytes.
      const blob = await (await fetch(photo.uri)).blob();
      form.append('photos', blob, name);
    } else {
      // React Native's FormData reads the file from its URI.
      form.append('photos', { uri: photo.uri, name, type: 'image/jpeg' } as unknown as Blob);
    }
    form.append('kinds', photo.kind);
  }
  return apiFetch<Scan>('/scans', { method: 'POST', body: form });
}

export const getScan = (id: string, signal?: AbortSignal) =>
  apiFetch<Scan>(`/scans/${encodeURIComponent(id)}`, { signal });

export type KrogerStore = {
  location_id: string;
  name: string;
  chain: string;
  address: string;
};

/** Kroger-family stores near a 5-digit ZIP. 503 (ApiError) when the server has no Kroger keys. */
export const findKrogerStores = (zip: string) =>
  apiFetch<{ stores: KrogerStore[] }>(`/stores/kroger?zip=${encodeURIComponent(zip)}`);

export type StoreSuggestion = {
  name: string;
  /** Plans there can use the user's receipt prices from the last 60 days. */
  has_receipt_prices: boolean;
};

/** A3's store suggestions: stores from the user's receipts first, then common chains. */
export const getStoreSuggestions = (signal?: AbortSignal) =>
  apiFetch<{ stores: StoreSuggestion[] }>('/stores/suggestions', { signal });
