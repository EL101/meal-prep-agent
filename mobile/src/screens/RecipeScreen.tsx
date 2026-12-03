import { router } from 'expo-router';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ChevronLeftIcon, ClockIcon, SnowflakeIcon } from '../components/Icons';
import type { Plan, Recipe } from '../lib/plans';
import { formatNumber } from '../plan/draft';
import { ingredientAmount } from '../plan/units';
import { monthDay, parseDay, weekdayName } from '../plan/week';
import { colors, fonts } from '../theme';
import { weekStyles } from './WeekScreen';

// One dish from the plan: when it's cooked, what goes in the whole batch, and how to make it.
export default function RecipeScreen({ plan, recipe }: { plan: Plan; recipe: Recipe }) {
  const insets = useSafeAreaInsets();
  const cookDay = parseDay(recipe.cook_day);
  const meals = plan.meals.filter((m) => m.recipe_id === recipe.id).length;
  const servings = Math.round(recipe.batch_servings * 100) / 100;

  return (
    <View style={styles.screen}>
      <View style={[styles.header, { paddingTop: insets.top + 10 }]}>
        <Pressable onPress={() => router.back()} hitSlop={8} style={styles.back} accessibilityRole="button" accessibilityLabel="Back">
          <ChevronLeftIcon />
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 32 }]}>
        <Text style={styles.muted}>
          Cook {weekdayName(cookDay)}, {monthDay(cookDay)}
        </Text>
        <Text style={styles.title} accessibilityRole="header">
          {recipe.name}
        </Text>

        <View style={styles.facts}>
          <View style={styles.fact}>
            <ClockIcon size={16} color={colors.inkMuted} />
            <Text style={styles.factText}>{recipe.active_minutes} min hands-on</Text>
          </View>
          <Text style={styles.factText}>
            Makes {servings} {servings === 1 ? 'serving' : 'servings'} for {meals} {meals === 1 ? 'meal' : 'meals'}
          </Text>
          <Text style={styles.factText}>
            {formatNumber(recipe.kcal_per_serving)} kcal · {recipe.protein_g_per_serving} g protein a serving
          </Text>
        </View>

        {recipe.needs_freezing ? (
          <View style={styles.freeze}>
            <SnowflakeIcon size={16} color={colors.orangeTintText} />
            <Text style={styles.freezeText}>
              Freeze the portions for meals 4 or more days after cooking, and thaw them in the fridge the night before.
            </Text>
          </View>
        ) : null}

        <Text style={styles.sectionLabel} accessibilityRole="header">
          Ingredients for the batch
        </Text>
        <View style={weekStyles.card}>
          {recipe.ingredients.map((ing, i) => (
            <View key={`${ing.name}-${i}`}>
              {i > 0 ? <View style={weekStyles.hr} /> : null}
              <View style={styles.ingredient}>
                <Text style={styles.ingredientName}>{capitalize(ing.name)}</Text>
                <Text style={styles.muted}>{ingredientAmount(ing)}</Text>
              </View>
            </View>
          ))}
        </View>

        <Text style={styles.sectionLabel} accessibilityRole="header">
          Steps
        </Text>
        <View style={styles.steps}>
          {recipe.steps.map((step, i) => (
            <View key={i} style={styles.step}>
              <View style={styles.stepNumber}>
                <Text style={styles.stepNumberText}>{i + 1}</Text>
              </View>
              <Text style={styles.stepText}>{step}</Text>
            </View>
          ))}
        </View>
      </ScrollView>
    </View>
  );
}

function capitalize(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  header: { paddingHorizontal: 24 },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  content: { paddingHorizontal: 24, paddingTop: 8 },
  muted: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  title: { marginTop: 2, fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4, color: colors.ink },
  facts: { marginTop: 12, gap: 4 },
  fact: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  factText: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  freeze: {
    marginTop: 16,
    padding: 12,
    borderRadius: 12,
    backgroundColor: colors.orangeTint,
    flexDirection: 'row',
    gap: 8,
  },
  freezeText: { flex: 1, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.orangeTintText },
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
  ingredient: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    gap: 12,
    paddingVertical: 12,
    paddingHorizontal: 16,
  },
  ingredientName: { flex: 1, fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, color: colors.ink },
  steps: { gap: 14 },
  step: { flexDirection: 'row', gap: 12 },
  stepNumber: {
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: colors.tomatoTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepNumberText: { fontFamily: fonts.semiBold, fontSize: 14, color: colors.tomatoTintText },
  stepText: { flex: 1, fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.ink },
});
