import { router } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { StepButton } from '../../components/Controls';
import DraftLoadFailed from '../../components/DraftLoadFailed';
import FlowScreen, { FlowButton, FlowLoading } from '../../components/FlowScreen';
import { StoreIcon } from '../../components/Icons';
import KrogerStorePicker from '../../components/KrogerStorePicker';
import StoreSuggestions from '../../components/StoreSuggestions';
import { budgetErrors, LIMITS, parseMoney, proteinShare } from '../../plan/draft';
import { usePlanDraft } from '../../plan/usePlanDraft';
import { colors, fonts } from '../../theme';

// A3: weekly budget, store, and daily calorie and protein goals.
export default function BudgetScreen() {
  const { draft, dispatch } = usePlanDraft();
  // Errors show once Next has been tried, not while typing the first time.
  const [showErrors, setShowErrors] = useState(false);

  if (draft.status === 'loading') return <FlowLoading />;
  if (draft.status === 'failed') return <DraftLoadFailed step={3} />;

  const errors = budgetErrors(draft);
  const share = proteinShare(draft);
  const budget = parseMoney(draft.budget);
  const { min, max } = LIMITS.budgetDollars;

  const next = () => {
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }
    router.push('/plan/cook');
  };

  return (
    <FlowScreen
      step={3}
      onBack={() => router.back()}
      title="Budget and goals"
      subtitle="Your budget is for new groceries, on top of what’s in your kitchen."
      footer={<FlowButton label="Next" onPress={next} />}
    >
      <View style={[styles.card, { marginTop: 24 }]}>
        <Text style={styles.cardLabel}>Weekly grocery budget</Text>
        <View style={styles.budgetRow}>
          <StepButton
            kind="minus"
            label="Lower budget by $5"
            onPress={() => dispatch({ type: 'stepBudget', direction: -1 })}
            disabled={budget !== null && budget <= min}
          />
          <View style={styles.budgetValue}>
            {/* The $ is part of the text so the amount stays centered between the buttons. */}
            <TextInput
              value={`$${draft.budget}`}
              onChangeText={(text) => dispatch({ type: 'set', patch: { budget: text.replaceAll('$', '') } })}
              keyboardType="decimal-pad"
              inputMode="decimal"
              maxLength={7}
              selectTextOnFocus
              accessibilityLabel="Weekly grocery budget in dollars"
              style={styles.budgetInput}
            />
          </View>
          <StepButton
            kind="plus"
            label="Raise budget by $5"
            onPress={() => dispatch({ type: 'stepBudget', direction: 1 })}
            disabled={budget !== null && budget >= max}
          />
        </View>
        {showErrors && errors.budget ? <Text style={styles.error}>{errors.budget}</Text> : null}
        <View style={styles.hr} />
        <View style={styles.storeRow}>
          <StoreIcon size={20} color={colors.inkMuted} />
          <TextInput
            value={draft.storeName}
            onChangeText={(text) => dispatch({ type: 'set', patch: { storeName: text } })}
            placeholder="Where you shop, e.g. Trader Joe’s"
            placeholderTextColor={colors.inkMuted}
            maxLength={100}
            autoCapitalize="words"
            accessibilityLabel="Store"
            style={styles.storeInput}
          />
        </View>
        <StoreSuggestions
          value={draft.storeName}
          onPick={(storeName) => dispatch({ type: 'set', patch: { storeName } })}
        />
        {showErrors && errors.store ? <Text style={styles.error}>{errors.store}</Text> : null}
        <KrogerStorePicker
          picked={draft.krogerLocationId !== null}
          onPick={(store) =>
            dispatch({ type: 'pickKrogerStore', name: store.name, locationId: store.location_id })
          }
        />
      </View>

      <View style={[styles.card, { marginTop: 14 }]}>
        <Text style={styles.cardLabel}>Daily goals</Text>
        <View style={styles.goals}>
          <GoalField
            label="Calories"
            unit="kcal"
            value={draft.kcal}
            onChange={(kcal) => dispatch({ type: 'set', patch: { kcal } })}
            invalid={showErrors && !!errors.kcal}
          />
          <GoalField
            label="Protein"
            unit="g"
            value={draft.protein}
            onChange={(protein) => dispatch({ type: 'set', patch: { protein } })}
            invalid={showErrors && !!errors.protein}
          />
        </View>
        {showErrors && (errors.kcal || errors.protein) ? (
          <Text style={styles.error}>{[errors.kcal, errors.protein].filter(Boolean).join(' ')}</Text>
        ) : share !== null && !errors.kcal && !errors.protein ? (
          <Text style={styles.note}>That’s about {share}% of your calories from protein.</Text>
        ) : null}
      </View>
    </FlowScreen>
  );
}

type GoalFieldProps = {
  label: string;
  unit: string;
  value: string;
  onChange: (text: string) => void;
  invalid: boolean;
};

function GoalField({ label, unit, value, onChange, invalid }: GoalFieldProps) {
  return (
    <View style={styles.goal}>
      <Text style={styles.goalLabel}>{label}</Text>
      <View style={[styles.field, invalid && styles.fieldInvalid]}>
        <TextInput
          value={value}
          onChangeText={onChange}
          keyboardType="number-pad"
          inputMode="numeric"
          maxLength={5}
          selectTextOnFocus
          accessibilityLabel={`Daily ${label.toLowerCase()} in ${unit === 'g' ? 'grams' : unit}`}
          style={styles.fieldInput}
        />
        <Text style={styles.unit}>{unit}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 20,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
  },
  cardLabel: { fontFamily: fonts.semiBold, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  budgetRow: { marginTop: 12, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  budgetValue: { flex: 1, marginHorizontal: 8 },
  budgetInput: {
    width: '100%',
    textAlign: 'center',
    paddingVertical: 0,
    fontFamily: fonts.bold,
    fontSize: 44,
    lineHeight: 52,
    letterSpacing: -1,
    color: colors.ink,
  },
  hr: { height: 1, backgroundColor: colors.cardBorder, marginTop: 18, marginBottom: 6 },
  storeRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  storeInput: {
    flex: 1,
    height: 44,
    fontFamily: fonts.regular,
    fontSize: 16,
    color: colors.ink,
  },
  goals: { marginTop: 12, flexDirection: 'row', gap: 12 },
  goal: { flex: 1 },
  goalLabel: { marginBottom: 6, fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  field: {
    height: 54,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 16,
  },
  fieldInvalid: { borderColor: colors.tomatoDeep },
  fieldInput: {
    flex: 1,
    minWidth: 0,
    height: '100%',
    fontFamily: fonts.semiBold,
    fontSize: 16,
    color: colors.ink,
  },
  unit: { fontFamily: fonts.regular, fontSize: 14, color: colors.inkMuted },
  note: { marginTop: 12, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  error: { marginTop: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.link },
});
