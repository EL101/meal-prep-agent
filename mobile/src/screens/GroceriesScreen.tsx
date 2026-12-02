import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { CheckIcon, ChevronDownIcon, ChevronRightIcon } from '../components/Icons';
import type { GroceryItem, Plan } from '../lib/plans';
import { dollars, groceryAmount, grocerySections, priceNote } from '../plan/week';
import { colors, fonts } from '../theme';
import { weekStyles } from './WeekScreen';

// A6 "Groceries": what to buy by category, the estimated total against the budget, and
// what's already in the kitchen.
export default function GroceriesScreen({ plan }: { plan: Plan }) {
  const insets = useSafeAreaInsets();
  const [checked, toggle] = useCheckedItems(plan.id);
  const [showKitchen, setShowKitchen] = useState(false);

  const sections = grocerySections(plan.grocery_items);
  const toBuy = sections.reduce((n, s) => n + s.items.length, 0);
  const inKitchen = plan.grocery_items
    .filter((i) => i.in_kitchen)
    .sort((a, b) => a.name.localeCompare(b.name));
  const total = plan.est_total_cents ?? plan.grocery_items.reduce((sum, i) => sum + i.price_cents, 0);
  const under = plan.budget_cents - total;
  const share = plan.budget_cents > 0 ? Math.min(1, total / plan.budget_cents) : 0;

  return (
    <ScrollView style={styles.screen} contentContainerStyle={[styles.content, { paddingTop: insets.top + 24 }]}>
      {plan.store_name ? <Text style={styles.muted}>{plan.store_name}</Text> : null}
      <Text style={styles.title} accessibilityRole="header">
        Groceries
      </Text>

      <View style={[weekStyles.card, styles.totalCard]}>
        <View style={styles.between}>
          <Text style={styles.muted}>Estimated total</Text>
          {under >= 0 ? (
            <View style={styles.tag}>
              <Text style={styles.tagText}>{dollars(under)} under</Text>
            </View>
          ) : (
            // Only a swap can take a plan over budget.
            <View style={[styles.tag, styles.overTag]}>
              <Text style={[styles.tagText, styles.overTagText]}>{dollars(-under)} over</Text>
            </View>
          )}
        </View>
        <Text style={styles.total}>{dollars(total)}</Text>
        <View
          style={styles.track}
          accessibilityRole="progressbar"
          accessibilityLabel="Share of budget"
          accessibilityValue={{ min: 0, max: 100, now: Math.round(share * 100) }}
        >
          <View style={[styles.fill, { width: `${share * 100}%` }]} />
        </View>
        <View style={[styles.between, styles.totalFooter]}>
          <Text style={styles.xsMuted}>
            {toBuy} {toBuy === 1 ? 'item' : 'items'} to buy
          </Text>
          <Text style={styles.xsMuted}>Budget {dollars(plan.budget_cents)}</Text>
        </View>
      </View>
      <Text style={styles.priceNote}>
        {priceNote(plan.grocery_items, plan.store_name)}{' '}
        {under >= 0
          ? 'The plan stays a little under budget so price changes and tax don’t push you over.'
          : 'A swap took this week over your budget.'}
      </Text>

      {sections.map((section) => (
        <View key={section.key}>
          <Text style={styles.sectionLabel} accessibilityRole="header">
            {section.label}
          </Text>
          <View style={weekStyles.card}>
            {section.items.map((item, i) => (
              <View key={item.id}>
                {i > 0 ? <View style={weekStyles.hr} /> : null}
                <ItemRow item={item} checked={checked.has(item.id)} onToggle={() => toggle(item.id)} />
              </View>
            ))}
          </View>
        </View>
      ))}

      {inKitchen.length > 0 ? (
        <View style={[weekStyles.card, styles.kitchen]}>
          <Pressable
            onPress={() => setShowKitchen((v) => !v)}
            style={styles.kitchenHeader}
            accessibilityRole="button"
            accessibilityState={{ expanded: showKitchen }}
          >
            <View style={styles.flex}>
              <Text style={styles.kitchenTitle}>Already in your kitchen</Text>
              <Text style={styles.muted}>
                {inKitchen.length} {inKitchen.length === 1 ? 'item' : 'items'}, no need to buy
              </Text>
            </View>
            {showKitchen ? (
              <ChevronDownIcon size={20} color={colors.inkMuted} />
            ) : (
              <ChevronRightIcon size={20} color={colors.inkMuted} />
            )}
          </Pressable>
          {showKitchen
            ? inKitchen.map((item) => (
                <View key={item.id}>
                  <View style={weekStyles.hr} />
                  <View style={styles.kitchenRow}>
                    <Text style={styles.itemName}>{item.name}</Text>
                    <Text style={styles.muted}>{groceryAmount(item)}</Text>
                  </View>
                </View>
              ))
            : null}
        </View>
      ) : null}
    </ScrollView>
  );
}

function ItemRow({ item, checked, onToggle }: { item: GroceryItem; checked: boolean; onToggle: () => void }) {
  return (
    <Pressable
      onPress={onToggle}
      style={styles.itemRow}
      accessibilityRole="checkbox"
      accessibilityState={{ checked }}
      accessibilityLabel={`${item.name}, ${groceryAmount(item)}, ${dollars(item.price_cents)}`}
    >
      <View style={[styles.check, checked && styles.checkOn]}>
        {checked ? <CheckIcon size={16} color={colors.white} /> : null}
      </View>
      <View style={styles.flex}>
        <Text style={[styles.itemName, checked && styles.done]}>{item.name}</Text>
        <Text style={styles.muted}>{groceryAmount(item)}</Text>
      </View>
      <Text style={[styles.price, checked && styles.done]}>{dollars(item.price_cents)}</Text>
    </Pressable>
  );
}

/** Ticked-off items for one plan, kept on the device so they survive closing the app. */
function useCheckedItems(planId: string): [Set<string>, (id: string) => void] {
  const key = `groceries.checked.${planId}`;
  const [checked, setChecked] = useState<Set<string>>(new Set());
  // Ticks wait for the saved ones to load, so a quick tap can't overwrite them.
  const hydrated = useRef(false);

  useEffect(() => {
    let active = true;
    hydrated.current = false;
    setChecked(new Set());
    AsyncStorage.getItem(key)
      .then((raw) => {
        if (!active || !raw) return;
        const ids = JSON.parse(raw);
        if (Array.isArray(ids)) setChecked(new Set(ids.filter((id): id is string => typeof id === 'string')));
      })
      .catch(() => {})
      .finally(() => {
        if (active) hydrated.current = true;
      });
    return () => {
      active = false;
    };
  }, [key]);

  const toggle = useCallback(
    (id: string) => {
      if (!hydrated.current) return;
      setChecked((prev) => {
        const next = new Set(prev);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        AsyncStorage.setItem(key, JSON.stringify([...next])).catch(() => {});
        return next;
      });
    },
    [key],
  );

  return [checked, toggle];
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  content: { paddingHorizontal: 24, paddingBottom: 32 },
  flex: { flex: 1 },
  between: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  muted: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  xsMuted: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  title: { marginTop: 2, fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4, color: colors.ink },
  totalCard: { marginTop: 18, padding: 18 },
  tag: { height: 22, paddingHorizontal: 8, borderRadius: 11, backgroundColor: colors.orangeTint, justifyContent: 'center' },
  tagText: { fontFamily: fonts.semiBold, fontSize: 12, color: colors.orangeTintText },
  overTag: { backgroundColor: colors.tomatoTint },
  overTagText: { color: colors.tomatoTintText },
  total: { marginTop: 4, fontFamily: fonts.bold, fontSize: 36, lineHeight: 44, letterSpacing: -0.8, color: colors.ink },
  track: { marginTop: 12, height: 8, borderRadius: 4, backgroundColor: colors.track, overflow: 'hidden' },
  fill: { height: '100%', borderRadius: 4, backgroundColor: colors.tomatoDeep },
  totalFooter: { marginTop: 6 },
  priceNote: { marginTop: 8, fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  sectionLabel: {
    marginTop: 22,
    marginBottom: 8,
    fontFamily: fonts.semiBold,
    fontSize: 12,
    lineHeight: 16,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    color: colors.inkMuted,
  },
  itemRow: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12, paddingHorizontal: 16, minHeight: 56 },
  check: {
    width: 24,
    height: 24,
    borderRadius: 7,
    borderWidth: 1.5,
    borderColor: colors.checkBorder,
    backgroundColor: colors.white,
    alignItems: 'center',
    justifyContent: 'center',
  },
  checkOn: { backgroundColor: colors.ink, borderColor: colors.ink },
  itemName: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, color: colors.ink },
  done: { color: colors.inkMuted, textDecorationLine: 'line-through' },
  price: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.ink },
  kitchen: { marginTop: 22 },
  kitchenHeader: { flexDirection: 'row', alignItems: 'center', paddingVertical: 14, paddingHorizontal: 16, minHeight: 56 },
  kitchenTitle: { fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink },
  kitchenRow: { flexDirection: 'row', justifyContent: 'space-between', gap: 12, paddingVertical: 12, paddingHorizontal: 16 },
});
