import { router } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { CloseIcon } from '../components/Icons';
import { ApiError } from '../lib/api';
import { getPastRecipes, type PastRecipe, type Plan, type PlannedMeal } from '../lib/plans';
import { formatNumber } from '../plan/draft';
import { useCurrentPlan } from '../plan/useCurrentPlan';
import { monthDay, parseDay, weekdayName } from '../plan/week';
import { colors, fonts } from '../theme';
import { weekStyles } from './WeekScreen';

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; recipes: PastRecipe[] };

// Swap a meal on A5 for another dish of this week or one of the user's past recipes. The recipe replaces the meal's dish in
// every unlocked meal of the same batch, and the week is re-priced under the same budget.
export default function SwapScreen({ plan, meal }: { plan: Plan; meal: PlannedMeal }) {
  const insets = useSafeAreaInsets();
  const { swapMeal } = useCurrentPlan();
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string[] | null>(null);

  const recipe = plan.recipes.find((r) => r.id === meal.recipe_id);
  const day = parseDay(meal.date);
  // The meals that change: the dish's unlocked ones. Locked meals keep it.
  const changing = plan.meals.filter((m) => m.recipe_id === meal.recipe_id && !m.locked).length;
  const cookDay = recipe ? parseDay(recipe.cook_day) : null;

  const fetchRecipes = useCallback(
    (signal?: AbortSignal) => {
      setLoad({ kind: 'loading' });
      getPastRecipes(plan.id, meal.id, signal).then(
        (recipes) => setLoad({ kind: 'ready', recipes }),
        (e) => {
          if (signal?.aborted) return;
          setLoad({ kind: 'error', message: e instanceof ApiError && e.status !== 500 ? e.message : 'Couldn’t load your past recipes. Try again.' });
        },
      );
    },
    [plan.id, meal.id],
  );

  useEffect(() => {
    const controller = new AbortController();
    fetchRecipes(controller.signal);
    return () => controller.abort();
  }, [fetchRecipes]);

  const pick = async (past: PastRecipe) => {
    setBusy(past.id);
    setError(null);
    try {
      await swapMeal(meal.id, past.id);
      router.back();
    } catch (e) {
      setError(swapErrorLines(e));
      setBusy(null);
    }
  };

  return (
    <View style={styles.screen}>
      <View style={[styles.header, { paddingTop: insets.top + 10 }]}>
        <Pressable onPress={() => router.back()} hitSlop={8} style={styles.close} accessibilityRole="button" accessibilityLabel="Close">
          <CloseIcon />
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 32 }]}>
        <Text style={styles.muted}>
          Swap {weekdayName(day)} meal {meal.meal_number}
        </Text>
        <Text style={styles.title} accessibilityRole="header">
          {recipe?.name ?? 'This meal'}
        </Text>
        <Text style={styles.intro}>
          Pick another dish from this week or one of your past recipes. It takes the place of this dish in {changing}{' '}
          {changing === 1 ? 'meal' : 'meals'}
          {cookDay ? ` cooked ${weekdayName(cookDay)}` : ''}, and your week is re-priced under the same budget. Locked meals stay as they are.
        </Text>

        {error ? (
          <View style={styles.errorBox} accessibilityRole="alert">
            {error.map((line) => (
              <Text key={line} style={styles.errorText}>
                {line}
              </Text>
            ))}
          </View>
        ) : null}

        {load.kind === 'loading' ? <ActivityIndicator style={styles.spinner} color={colors.tomato} /> : null}

        {load.kind === 'error' ? (
          <View style={styles.empty}>
            <Text style={styles.muted}>{load.message}</Text>
            <Pressable onPress={() => fetchRecipes()} style={({ pressed }) => [styles.retry, pressed && styles.pressed]} accessibilityRole="button">
              <Text style={styles.retryText}>Try again</Text>
            </Pressable>
          </View>
        ) : null}

        {load.kind === 'ready' && load.recipes.length === 0 ? (
          <Text style={[styles.muted, styles.empty]}>
            Nothing to swap in yet. Dishes from your earlier plans show up here.
          </Text>
        ) : null}

        {load.kind === 'ready'
          ? sections(load.recipes).map(({ title, recipes }) => (
              <View key={title}>
                <Text style={styles.sectionLabel} accessibilityRole="header">
                  {title}
                </Text>
                <View style={weekStyles.card}>
                  {recipes.map((past, i) => (
                    <View key={past.id}>
                      {i > 0 ? <View style={weekStyles.hr} /> : null}
                      <PastRow past={past} busy={busy === past.id} disabled={busy !== null} onPick={() => pick(past)} />
                    </View>
                  ))}
                </View>
              </View>
            ))
          : null}
      </ScrollView>
    </View>
  );
}

function PastRow({
  past,
  busy,
  disabled,
  onPick,
}: {
  past: PastRecipe;
  busy: boolean;
  disabled: boolean;
  onPick: () => void;
}) {
  const blocked = past.problems.length > 0;
  return (
    <Pressable
      onPress={onPick}
      disabled={disabled || blocked}
      style={({ pressed }) => [styles.row, pressed && styles.pressed]}
      accessibilityRole="button"
      accessibilityState={{ disabled: disabled || blocked, busy }}
      accessibilityHint={blocked ? past.problems.join(' ') : 'Swaps this recipe in'}
    >
      <View style={styles.rowText}>
        <Text style={[styles.name, blocked && styles.blockedText]}>{past.name}</Text>
        <Text style={styles.details}>
          {formatNumber(past.kcal_per_serving)} kcal · {past.protein_g_per_serving} g protein a serving · {past.active_minutes} min
        </Text>
        {past.in_this_plan ? null : (
          <Text style={styles.details}>From the week of {monthDay(parseDay(past.week_start))}</Text>
        )}
        {past.problems.map((p) => (
          <Text key={p} style={styles.problem}>
            {p}
          </Text>
        ))}
      </View>
      {busy ? <ActivityIndicator color={colors.tomato} /> : null}
    </Pressable>
  );
}

/** This week's other dishes, then past recipes; empty sections left out. */
function sections(recipes: PastRecipe[]) {
  return [
    { title: 'This week', recipes: recipes.filter((r) => r.in_this_plan) },
    { title: 'Past recipes', recipes: recipes.filter((r) => !r.in_this_plan) },
  ].filter((s) => s.recipes.length > 0);
}

/** What to show when a swap didn't go through: every reason it was blocked, or the error. */
function swapErrorLines(e: unknown): string[] {
  if (e instanceof ApiError) {
    const reasons = (e.body as { detail?: { reasons?: unknown } } | undefined)?.detail?.reasons;
    if (Array.isArray(reasons) && reasons.every((r) => typeof r === 'string') && reasons.length > 0) {
      return reasons;
    }
    if (e.status === 409 || e.status === 404 || e.status === 422) return [e.message];
    return [`The server returned an error (${e.status}). Try again in a moment.`];
  }
  return ['Couldn’t reach the server. Check your connection and try again.'];
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  header: { paddingHorizontal: 24 },
  close: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  content: { paddingHorizontal: 24, paddingTop: 8 },
  muted: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  title: { marginTop: 2, fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4, color: colors.ink },
  intro: { marginTop: 8, fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, color: colors.ink },
  spinner: { marginTop: 32 },
  empty: { marginTop: 24, gap: 12, alignItems: 'flex-start' },
  retry: {
    minHeight: 44,
    paddingHorizontal: 16,
    borderRadius: 22,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    justifyContent: 'center',
  },
  retryText: { fontFamily: fonts.semiBold, fontSize: 14, color: colors.link },
  errorBox: { marginTop: 16, padding: 12, borderRadius: 12, backgroundColor: colors.tomatoTint, gap: 4 },
  errorText: { fontFamily: fonts.semiBold, fontSize: 14, lineHeight: 20, color: colors.tomatoTintText },
  sectionLabel: {
    marginTop: 24,
    marginBottom: 8,
    fontFamily: fonts.semiBold,
    fontSize: 12,
    lineHeight: 16,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    color: colors.inkMuted,
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12, paddingHorizontal: 16, borderRadius: 16 },
  rowText: { flex: 1, minWidth: 0 },
  pressed: { opacity: 0.6 },
  name: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, color: colors.ink },
  blockedText: { color: colors.inkMuted },
  details: { marginTop: 2, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  problem: { marginTop: 4, fontFamily: fonts.regular, fontSize: 13, lineHeight: 18, color: colors.link },
});
