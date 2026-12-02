import { useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text } from 'react-native';

import { getStoreSuggestions, type StoreSuggestion } from '../lib/scans';
import { colors, fonts } from '../theme';

const MAX_SHOWN = 8;

type Props = {
  /** What's typed in the store field; suggestions narrow to match it. */
  value: string;
  onPick: (name: string) => void;
};

// Same idea as the server's store_key, loosely: case, apostrophes and spacing don't matter.
const fold = (text: string) => text.toLowerCase().replace(/['’`\-&.]/g, '').replace(/\s+/g, ' ').trim();

/** Tappable stores under A3's store field. Stores you've scanned receipts from come first. */
export default function StoreSuggestions({ value, onPick }: Props) {
  const [stores, setStores] = useState<StoreSuggestion[]>([]);

  useEffect(() => {
    const controller = new AbortController();
    getStoreSuggestions(controller.signal)
      .then((result) => setStores(Array.isArray(result?.stores) ? result.stores : []))
      // Suggestions are a shortcut; typing the store still works without them.
      .catch(() => {});
    return () => controller.abort();
  }, []);

  const typed = fold(value);
  if (stores.some((s) => fold(s.name) === typed)) return null;
  const shown = stores
    .filter((s) => !typed || fold(s.name).includes(typed))
    .slice(0, MAX_SHOWN);
  if (shown.length === 0) return null;

  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      keyboardShouldPersistTaps="handled"
      contentContainerStyle={styles.row}
      accessibilityLabel="Store suggestions"
    >
      {shown.map((store) => (
        <Pressable
          key={store.name}
          onPress={() => onPick(store.name)}
          accessibilityRole="button"
          accessibilityHint={store.has_receipt_prices ? 'Uses prices from your receipts' : undefined}
          style={({ pressed }) => [
            styles.chip,
            store.has_receipt_prices && styles.chipPriced,
            pressed && { backgroundColor: colors.whitePressed },
          ]}
        >
          <Text style={styles.chipText}>{store.name}</Text>
          {store.has_receipt_prices ? <Text style={styles.chipTag}>Your prices</Text> : null}
        </Pressable>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  row: { gap: 8, paddingTop: 8, paddingBottom: 4, paddingRight: 8 },
  chip: {
    height: 34,
    paddingHorizontal: 12,
    borderRadius: 17,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  chipPriced: { borderColor: colors.orange, backgroundColor: colors.orangeTint },
  chipText: { fontFamily: fonts.semiBold, fontSize: 14, color: colors.ink },
  chipTag: { fontFamily: fonts.regular, fontSize: 12, color: colors.orangeTintText },
});
