import { router } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { LockIcon, RefreshIcon, SnowflakeIcon, SwapIcon, UnlockIcon } from '../components/Icons';
import { type Plan, type PlannedMeal, type Quota, type Recipe } from '../lib/plans';
import { formatNumber } from '../plan/draft';
import { useCurrentPlan } from '../plan/useCurrentPlan';
import {
  dollars,
  mealNutrition,
  mealsByDay,
  monthDay,
  nextPlanDay,
  parseDay,
  portionText,
  shortDate,
  weekRange,
  weekdayName,
} from '../plan/week';
import { colors, fonts } from '../theme';

// A5 "Your week": every meal by day, with its dish, calories and protein, and a lock.
export default function WeekScreen({ plan }: { plan: Plan }) {
  const insets = useSafeAreaInsets();
  const { quota, toggleLock, lockError, flushLocks } = useCurrentPlan();
  const recipes = new Map(plan.recipes.map((r) => [r.id, r]));
  const days = mealsByDay(plan.meals);

  return (
    <ScrollView
      style={styles.screen}
      contentContainerStyle={[styles.content, { paddingTop: insets.top + 24 }]}
    >
      <View style={styles.header}>
        <View style={styles.headerText}>
          <Text style={styles.muted}>{weekRange(plan)}</Text>
          <Text style={styles.title} accessibilityRole="header">
            Your week
          </Text>
        </View>
        <QuotaLine plan={plan} quota={quota} flushLocks={flushLocks} />
      </View>

      <View style={[styles.card, styles.stats]}>
        <BudgetStat plan={plan} />
        <View style={styles.statDivider} />
        <Stat value={plan.avg_kcal !== null ? formatNumber(plan.avg_kcal) : '–'} label="kcal a day" />
        <View style={styles.statDivider} />
        <Stat value={plan.avg_protein_g !== null ? `${plan.avg_protein_g} g` : '–'} label="protein a day" />
      </View>

      {plan.notes.map((note) => (
        <Text key={note} style={styles.note}>
          {note}
        </Text>
      ))}

      {lockError ? (
        <Text style={styles.error} accessibilityRole="alert">
          {lockError}
        </Text>
      ) : null}

      {days.map(({ date, day, meals }) => (
        <View key={date}>
          <View style={styles.dayHeader}>
            <Text style={styles.dayTitle} accessibilityRole="header">
              {weekdayName(day)}
            </Text>
            <Text style={styles.muted}>{monthDay(day)}</Text>
          </View>
          <View style={styles.card}>
            {meals.map((meal, i) => (
              <View key={meal.id}>
                {i > 0 ? <View style={styles.hr} /> : null}
                <MealRow meal={meal} recipe={recipes.get(meal.recipe_id)} onToggleLock={() => toggleLock(meal.id)} />
              </View>
            ))}
          </View>
        </View>
      ))}

      <View style={styles.hint}>
        <LockIcon size={14} color={colors.link} />
        <Text style={styles.hintText}>Locked meals stay put when you swap another meal or re-plan.</Text>
      </View>
    </ScrollView>
  );
}

/** The grocery total against the budget. A swap can take a plan over budget; it then says by how much. */
function BudgetStat({ plan }: { plan: Plan }) {
  const total = plan.est_total_cents;
  if (total === null) return <Stat value="–" label={`of ${dollars(plan.budget_cents)} budget`} />;
  const over = total - plan.budget_cents;
  if (over <= 0) return <Stat value={dollars(total)} label={`of ${dollars(plan.budget_cents)} budget`} />;
  return (
    <View style={styles.stat}>
      <Text style={[styles.statValue, styles.over]}>{dollars(total)}</Text>
      <Text style={[styles.statLabel, styles.overLabel]}>
        {dollars(over)} over {dollars(plan.budget_cents)} budget
      </Text>
    </View>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <View style={styles.stat}>
      <Text style={styles.statValue}>{value}</Text>
      <Text style={styles.statLabel}>{label}</Text>
    </View>
  );
}

function MealRow({
  meal,
  recipe,
  onToggleLock,
}: {
  meal: PlannedMeal;
  recipe: Recipe | undefined;
  onToggleLock: () => void;
}) {
  const nutrition = mealNutrition(meal, recipe);
  const portion = portionText(meal.portion);
  const details = [
    nutrition ? `${formatNumber(nutrition.kcal)} kcal · ${nutrition.protein} g protein` : null,
    portion,
  ].filter(Boolean);
  const name = recipe?.name ?? 'Meal';

  return (
    <View style={styles.mealRow}>
      <Pressable
        style={({ pressed }) => [styles.mealBody, pressed && styles.pressed]}
        onPress={() => recipe && router.push({ pathname: '/recipe/[id]', params: { id: recipe.id } })}
        accessibilityRole="button"
        accessibilityHint="Opens the recipe"
      >
        <Text style={styles.mealLabel}>Meal {meal.meal_number}</Text>
        <Text style={styles.mealName}>{name}</Text>
        <Text style={styles.mealDetails}>{details.join(' · ')}</Text>
        {meal.freeze ? (
          <View style={styles.freeze}>
            <SnowflakeIcon size={12} color={colors.orangeTintText} />
            <Text style={styles.freezeText}>From the freezer</Text>
          </View>
        ) : null}
      </Pressable>
      <Pressable
        onPress={() => router.push({ pathname: '/swap/[mealId]', params: { mealId: meal.id } })}
        disabled={meal.locked}
        style={({ pressed }) => [styles.lockButton, pressed && styles.pressed, meal.locked && styles.swapOff]}
        accessibilityRole="button"
        accessibilityLabel={`Swap ${name}, ${weekdayName(parseDay(meal.date))} meal ${meal.meal_number}`}
        accessibilityHint={meal.locked ? 'Unlock this meal to swap it' : 'Pick another dish from this week or a past recipe'}
        accessibilityState={{ disabled: meal.locked }}
      >
        <SwapIcon size={20} color={colors.inkMuted} />
      </Pressable>
      <Pressable
        onPress={onToggleLock}
        style={styles.lockButton}
        accessibilityRole="switch"
        accessibilityState={{ checked: meal.locked }}
        accessibilityLabel={`Lock ${name}, ${weekdayName(parseDay(meal.date))} meal ${meal.meal_number}`}
      >
        {meal.locked ? <LockIcon size={20} color={colors.link} /> : <UnlockIcon size={20} color={colors.lockOff} />}
      </Pressable>
    </View>
  );
}

/**
 * Top right of A5. Accounts with a weekly limit see when the next plan opens ("Next plan,
 * Sun, Dec 7"), or a button once it has. Unlimited accounts get Re-plan instead.
 */
function QuotaLine({ plan, quota, flushLocks }: { plan: Plan; quota: Quota | null; flushLocks: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!quota) return null;

  if (quota.limit === null) {
    const replan = async () => {
      setBusy(true);
      setError(null);
      try {
        // The new plan keeps the locks saved on the server, so let any lock just pressed land.
        await flushLocks();
        // The flow opens at A1 with every answer from this plan filled in; A4 starts the re-plan.
        router.push({ pathname: '/plan', params: { replan: plan.id } });
      } catch {
        setError('Couldn’t save your locked meals. Try again.');
      } finally {
        setBusy(false);
      }
    };
    return (
      <View style={styles.quota}>
        <Pressable
          onPress={replan}
          disabled={busy}
          style={({ pressed }) => [styles.replan, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityHint="Opens your answers to change, then makes a new plan for this week that keeps your locked meals"
          accessibilityState={{ busy, disabled: busy }}
        >
          {busy ? <ActivityIndicator size="small" color={colors.link} /> : <RefreshIcon size={16} color={colors.link} />}
          <Text style={styles.replanText}>Re-plan</Text>
        </Pressable>
        {error ? <Text style={styles.quotaError}>{error}</Text> : null}
      </View>
    );
  }

  if (quota.remaining !== null && quota.remaining > 0) {
    return (
      <View style={styles.quota}>
        <Pressable
          onPress={() => router.push('/plan')}
          style={({ pressed }) => [styles.replan, pressed && styles.pressed]}
          accessibilityRole="button"
        >
          <Text style={styles.replanText}>Plan next week</Text>
        </Pressable>
      </View>
    );
  }

  return (
    <View style={styles.quota}>
      <Text style={styles.quotaLabel}>Next plan</Text>
      <Text style={styles.quotaValue}>{shortDate(nextPlanDay(plan))}</Text>
    </View>
  );
}

export const weekStyles = StyleSheet.create({
  card: {
    backgroundColor: colors.white,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    borderRadius: 16,
  },
  hr: { height: 1, backgroundColor: colors.cardBorder, marginHorizontal: 16 },
});

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  content: { paddingHorizontal: 24, paddingBottom: 32 },
  header: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12 },
  headerText: { flex: 1 },
  muted: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  title: { marginTop: 2, fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4, color: colors.ink },
  quota: { alignItems: 'flex-end', gap: 4, paddingTop: 2, maxWidth: 160 },
  quotaLabel: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  quotaValue: { fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink },
  quotaError: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.link, textAlign: 'right' },
  replan: {
    minHeight: 44,
    paddingHorizontal: 14,
    borderRadius: 22,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  replanText: { fontFamily: fonts.semiBold, fontSize: 14, color: colors.link },
  card: weekStyles.card,
  hr: weekStyles.hr,
  stats: { marginTop: 18, padding: 16, flexDirection: 'row', gap: 8 },
  stat: { flex: 1 },
  statValue: { fontFamily: fonts.bold, fontSize: 20, lineHeight: 26, color: colors.ink },
  statLabel: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  over: { color: colors.link },
  overLabel: { fontFamily: fonts.semiBold, color: colors.link },
  statDivider: { width: 1, alignSelf: 'stretch', backgroundColor: colors.cardBorder },
  note: { marginTop: 12, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  error: { marginTop: 12, fontFamily: fonts.semiBold, fontSize: 14, lineHeight: 20, color: colors.link },
  dayHeader: {
    marginTop: 22,
    marginBottom: 10,
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
  },
  dayTitle: { fontFamily: fonts.semiBold, fontSize: 20, lineHeight: 26, letterSpacing: -0.2, color: colors.ink },
  mealRow: { flexDirection: 'row', alignItems: 'center', paddingRight: 6 },
  mealBody: { flex: 1, minWidth: 0, paddingVertical: 12, paddingLeft: 16, paddingRight: 8, borderRadius: 16 },
  pressed: { opacity: 0.6 },
  mealLabel: {
    fontFamily: fonts.semiBold,
    fontSize: 12,
    lineHeight: 16,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    color: colors.inkMuted,
  },
  mealName: { marginTop: 2, fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, color: colors.ink },
  mealDetails: { marginTop: 2, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  freeze: {
    marginTop: 6,
    alignSelf: 'flex-start',
    height: 22,
    paddingHorizontal: 8,
    borderRadius: 11,
    backgroundColor: colors.orangeTint,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  freezeText: { fontFamily: fonts.semiBold, fontSize: 12, color: colors.orangeTintText },
  lockButton: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  swapOff: { opacity: 0.35 },
  hint: { marginTop: 14, flexDirection: 'row', alignItems: 'center', gap: 6 },
  hintText: { flex: 1, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
});
