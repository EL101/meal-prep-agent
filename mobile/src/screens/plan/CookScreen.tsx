import Slider from '@react-native-community/slider';
import { router, usePreventRemove } from 'expo-router';
import { useEffect, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { AddChip, Chip, RemovableChip, Stepper } from '../../components/Controls';
import DraftLoadFailed from '../../components/DraftLoadFailed';
import FlowScreen, { FlowButton, FlowLoading } from '../../components/FlowScreen';
import { ApiError } from '../../lib/api';
import { config } from '../../lib/config';
import { createPlan, deviceTimeZone, replanPlan } from '../../lib/plans';
import {
  budgetErrors,
  cookDaysSummary,
  cookErrors,
  EQUIPMENT,
  formatMinutes,
  LIMITS,
  toPlanRequest,
  WEEKDAYS,
} from '../../plan/draft';
import { usePlanDraft } from '../../plan/usePlanDraft';
import { colors, fonts } from '../../theme';

const SLIDER_LABEL_WIDTH = 56;
const SLIDER_LABELS = [
  { minutes: 15, text: '15 min' },
  { minutes: 60, text: '1 hr' },
  { minutes: 120, text: '2 hr' },
  { minutes: 180, text: '3 hr' },
];

// A4: cook days, meals per day, time per session, equipment, preferences, never include.
// "Plan my week" starts the plan and moves on to the planning screen.
export default function CookScreen() {
  const { draft, dispatch } = usePlanDraft();
  const [showErrors, setShowErrors] = useState(false);
  const [busy, setBusy] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [newFood, setNewFood] = useState('');

  // An error from the last try may not apply once an answer changes.
  useEffect(() => setSubmitError(null), [draft]);
  // Leaving while the plan is being sent would drop its answer, so system back (Android) and
  // the swipe-back gesture (iOS) wait for it too, like the on-screen back button.
  usePreventRemove(busy, () => {});

  if (draft.status === 'loading') return <FlowLoading />;
  if (draft.status === 'failed') return <DraftLoadFailed step={4} />;

  const errors = cookErrors(draft);
  const { min: minMinutes, max: maxMinutes, step: minuteStep } = LIMITS.sessionMinutes;

  const addFood = () => {
    if (newFood.trim()) dispatch({ type: 'addRestricted', name: newFood });
    setNewFood('');
  };

  const submit = async () => {
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }
    // A3 checks its own answers before Next, but a back-and-forth edit could still leave one off.
    if (Object.keys(budgetErrors(draft)).length > 0) {
      router.navigate('/plan/budget');
      return;
    }
    setBusy(true);
    setSubmitError(null);
    try {
      const { tz, ...answers } = toPlanRequest(draft, deviceTimeZone());
      // A re-plan keeps the plan's locked meals and its week; anything else is a new plan.
      const plan = draft.replanOf
        ? await replanPlan(draft.replanOf, tz, answers)
        : await createPlan({ ...answers, tz });
      router.push({ pathname: '/plan/planning', params: { id: plan.id } });
    } catch (e) {
      // This week's plan is already being made: most likely the first try went through but its
      // answer was lost. Wait for that plan instead of reporting the limit.
      const pendingId = pendingPlanId(e);
      if (pendingId) {
        router.push({ pathname: '/plan/planning', params: { id: pendingId } });
        return;
      }
      setSubmitError(planErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <FlowScreen
      step={4}
      // Leaving while the plan is being sent would drop the answer, so back waits for it.
      onBack={() => {
        if (!busy) router.back();
      }}
      title="How you cook"
      subtitle="We picked sensible defaults. Change anything that’s off."
      footer={
        <>
          {submitError ? (
            <Text style={[styles.error, styles.submitError]} accessibilityRole="alert">
              {submitError}
            </Text>
          ) : null}
          <FlowButton label={draft.replanOf ? "Re-plan my week" : "Plan my week"} onPress={submit} busy={busy} />
        </>
      }
    >
      <Text style={[styles.h3, { marginTop: 28 }]}>Cook days</Text>
      <View style={styles.days}>
        {WEEKDAYS.map(({ day, letter, name }) => {
          const on = draft.cookDays.includes(day);
          return (
            <Pressable
              key={day}
              onPress={() => dispatch({ type: 'toggleCookDay', day })}
              accessibilityRole="checkbox"
              accessibilityLabel={name}
              accessibilityState={{ checked: on }}
              style={[styles.day, on && styles.dayOn]}
            >
              <Text style={[styles.dayText, on && { color: colors.white }]}>{letter}</Text>
            </Pressable>
          );
        })}
      </View>
      <Text style={showErrors && errors.cookDays ? styles.error : styles.note}>
        {showErrors && errors.cookDays ? errors.cookDays : cookDaysSummary(draft.cookDays)}
      </Text>

      <View style={[styles.rowBetween, { marginTop: 26 }]}>
        <View>
          <Text style={styles.h3}>Meals per day</Text>
          <Text style={styles.sub}>{draft.mealsPerDay * 7} meals a week</Text>
        </View>
        <Stepper
          label="Meals per day"
          value={draft.mealsPerDay}
          min={LIMITS.mealsPerDay.min}
          max={LIMITS.mealsPerDay.max}
          onChange={(mealsPerDay) => dispatch({ type: 'set', patch: { mealsPerDay } })}
        />
      </View>

      <View style={[styles.rowBetween, { marginTop: 26 }]}>
        <Text style={styles.h3}>Time per session</Text>
        <Text style={styles.sessionValue}>{formatMinutes(draft.sessionMinutes)}</Text>
      </View>
      <Slider
        style={styles.slider}
        value={draft.sessionMinutes}
        minimumValue={minMinutes}
        maximumValue={maxMinutes}
        step={minuteStep}
        onValueChange={(value) =>
          dispatch({ type: 'set', patch: { sessionMinutes: Math.round(value / minuteStep) * minuteStep } })
        }
        minimumTrackTintColor={colors.tomatoDeep}
        maximumTrackTintColor={colors.track}
        thumbTintColor={colors.tomatoDeep}
        accessibilityLabel="Time per cooking session"
        accessibilityValue={{ text: formatMinutes(draft.sessionMinutes) }}
      />
      <View style={styles.sliderLabels}>
        {SLIDER_LABELS.map(({ minutes, text }, i) => {
          const pct = ((minutes - minMinutes) / (maxMinutes - minMinutes)) * 100;
          // Each label is a fixed-width box centered on its tick; the end labels hug the edges.
          const align = i === 0 ? 'left' : i === SLIDER_LABELS.length - 1 ? 'right' : 'center';
          const offset = align === 'left' ? 0 : align === 'right' ? -SLIDER_LABEL_WIDTH : -SLIDER_LABEL_WIDTH / 2;
          return (
            <Text
              key={minutes}
              style={[styles.sliderLabel, { left: `${pct}%`, marginLeft: offset, textAlign: align }]}
            >
              {text}
            </Text>
          );
        })}
      </View>
      <Text style={styles.note}>Slide in 15-minute steps, up to 3 hours.</Text>

      <Text style={[styles.h3, { marginTop: 26 }]}>Kitchen</Text>
      <View style={styles.chips}>
        {EQUIPMENT.map(({ value, label }) => (
          <Chip
            key={value}
            label={label}
            selected={draft.equipment.includes(value)}
            onPress={() => dispatch({ type: 'toggleEquipment', value })}
          />
        ))}
      </View>

      <Text style={[styles.h3, { marginTop: 26 }]}>
        Preferences <Text style={styles.optional}>(optional)</Text>
      </Text>
      <TextInput
        value={draft.preferences}
        onChangeText={(preferences) => dispatch({ type: 'set', patch: { preferences } })}
        multiline
        maxLength={LIMITS.preferences}
        placeholder="Easy recipes with few dishes. More chicken than beef."
        placeholderTextColor={colors.inkMuted}
        accessibilityLabel="Preferences"
        style={styles.textArea}
        textAlignVertical="top"
      />
      <Text style={styles.note}>
        e.g. “Make it easy to cook”, “Only have 3 unique dishes”, “No seed oils”
      </Text>

      <Text style={[styles.h3, { marginTop: 26 }]}>Never include</Text>
      <View style={styles.restrictedCard}>
        <View style={styles.chipsTight}>
          {draft.restricted.map((name) => (
            <RemovableChip
              key={name}
              label={capitalize(name)}
              onRemove={() => dispatch({ type: 'removeRestricted', name })}
            />
          ))}
          {adding ? (
            <TextInput
              value={newFood}
              onChangeText={setNewFood}
              onSubmitEditing={addFood}
              onBlur={() => {
                addFood();
                setAdding(false);
              }}
              submitBehavior="submit"
              {...KEEP_FOCUS_ON_SUBMIT_WEB}
              returnKeyType="done"
              autoFocus
              maxLength={LIMITS.restricted.length}
              placeholder="Food name"
              placeholderTextColor={colors.inkMuted}
              accessibilityLabel="Food to never include"
              style={styles.foodInput}
            />
          ) : draft.restricted.length < LIMITS.restricted.count ? (
            <AddChip label="Add food" onPress={() => setAdding(true)} />
          ) : null}
        </View>
      </View>
      <Text style={styles.note}>e.g. allergies, foods you dislike</Text>
    </FlowScreen>
  );
}

// Keeps the field open after Return so several foods can be added in a row. Native reads
// submitBehavior; react-native-web only reads the older blurOnSubmit, which RN's types dropped.
const KEEP_FOCUS_ON_SUBMIT_WEB = (Platform.OS === 'web' ? { blurOnSubmit: false } : {}) as object;

function capitalize(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function pendingPlanId(e: unknown): string | null {
  // 429 for a new plan over the weekly limit, 409 for a re-plan while one is being made.
  if (!(e instanceof ApiError) || (e.status !== 429 && e.status !== 409)) return null;
  const id = (e.body as { detail?: { pending_plan_id?: unknown } } | undefined)?.detail?.pending_plan_id;
  return typeof id === 'string' && id ? id : null;
}

function planErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 429) {
      const resetsAt = (e.body as { detail?: { resets_at?: string } } | undefined)?.detail?.resets_at;
      const when = resetsAt
        ? new Date(resetsAt).toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })
        : null;
      return when
        ? `You’ve used this week’s plan. Your next one opens ${when}.`
        : 'You’ve used this week’s plan.';
    }
    if (e.status === 401) return 'Your sign-in ran out. Sign out and back in, then try again.';
    if (e.status === 422) return 'Something in your answers didn’t go through. Check them and try again.';
    return `The server returned an error (${e.status}). Try again in a moment.`;
  }
  return __DEV__ ? `Couldn’t reach the server at ${config.apiUrl}.` : 'Check your connection and try again.';
}

const styles = StyleSheet.create({
  h3: { fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink },
  optional: { fontFamily: fonts.regular, color: colors.inkMuted },
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  note: { marginTop: 8, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  error: { marginTop: 8, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.link },
  submitError: { marginTop: 0, marginBottom: 10, textAlign: 'center' },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  days: { marginTop: 12, flexDirection: 'row', justifyContent: 'space-between' },
  day: {
    width: 40,
    height: 40,
    borderRadius: 20,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dayOn: { backgroundColor: colors.tomatoDeep, borderColor: colors.tomatoDeep },
  dayText: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.ink },
  sessionValue: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.link },
  slider: { marginTop: 8, height: 40 },
  sliderLabels: { position: 'relative', height: 16, marginHorizontal: 12, marginTop: 2 },
  sliderLabel: {
    position: 'absolute',
    width: SLIDER_LABEL_WIDTH,
    fontFamily: fonts.regular,
    fontSize: 12,
    lineHeight: 16,
    color: colors.inkMuted,
  },
  chips: { marginTop: 12, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chipsTight: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  textArea: {
    marginTop: 12,
    minHeight: 96,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    paddingHorizontal: 16,
    paddingTop: 14,
    paddingBottom: 14,
    fontFamily: fonts.regular,
    fontSize: 16,
    lineHeight: 22,
    color: colors.ink,
  },
  restrictedCard: {
    marginTop: 12,
    padding: 12,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
  },
  foodInput: {
    height: 36,
    minWidth: 140,
    paddingHorizontal: 14,
    borderRadius: 18,
    borderWidth: 1.5,
    borderColor: colors.tomatoDeep,
    fontFamily: fonts.regular,
    fontSize: 14,
    color: colors.ink,
  },
});
