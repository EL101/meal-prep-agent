import { router, useLocalSearchParams, usePreventRemove } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { FlowButton } from '../../components/FlowScreen';
import { ApiError } from '../../lib/api';
import { getPlan, type Plan } from '../../lib/plans';
import { centsToDollarText, formatNumber, parseMoney } from '../../plan/draft';
import { usePlanDraft } from '../../plan/usePlanDraft';
import { colors, fonts } from '../../theme';

const mascot = require('../../../assets/mascot.png');

export const POLL_INTERVAL_MS = 2000;
// A poll that hasn't answered by then is cut off and counts as a failed one, so a stalled
// request can't leave the screen spinning with no way out.
const POLL_TIMEOUT_MS = 15_000;
// Polls that fail in a row (network, 5xx) before the screen says so. One blip is ignored.
const MAX_FAILED_POLLS = 5;
// Generation usually takes 20 to 60 seconds; past this, say it's slow but keep waiting.
const SLOW_AFTER_MS = 90_000;

type State =
  | { kind: 'pending' }
  | { kind: 'ready'; plan: Plan }
  | { kind: 'failed'; message: string }
  | { kind: 'unreachable' };

// "Planning your week" (/plan/planning?id=…): polls GET /plans/{id} every 2 seconds until the plan is ready or failed.
export default function PlanningScreen() {
  const planId = String(useLocalSearchParams<{ id: string }>().id ?? '');
  const { draft } = usePlanDraft();
  const insets = useSafeAreaInsets();
  const [state, setState] = useState<State>({ kind: 'pending' });
  const [slow, setSlow] = useState(false);
  // Bumped by "Try again" to restart polling after the server couldn't be reached.
  const [attempt, setAttempt] = useState(0);
  const startedAt = useRef(Date.now());

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let inFlight: AbortController | undefined;
    let failures = 0;

    // Each poll waits for the last one to answer, so slow responses never pile up.
    const poll = async () => {
      const controller = new AbortController();
      inFlight = controller;
      let deadline: ReturnType<typeof setTimeout> | undefined;
      // The deadline covers the whole poll, including the sign-in refresh apiFetch may wait on
      // before the request starts. A late answer after it is ignored.
      const timedOut = new Promise<never>((_, reject) => {
        deadline = setTimeout(() => {
          controller.abort();
          reject(new Error('Poll timed out'));
        }, POLL_TIMEOUT_MS);
      });
      try {
        const plan = await Promise.race([getPlan(planId, controller.signal), timedOut]);
        if (!active) return;
        failures = 0;
        if (plan.status === 'ready') {
          setState({ kind: 'ready', plan });
          return;
        }
        if (plan.status === 'failed') {
          setState({ kind: 'failed', message: plan.error || 'We couldn’t make this plan.' });
          return;
        }
      } catch (e) {
        if (!active) return;
        if (e instanceof ApiError && e.status === 404) {
          setState({ kind: 'failed', message: 'This plan is gone. Start a new one.' });
          return;
        }
        failures += 1;
        if (failures >= MAX_FAILED_POLLS) {
          setState({ kind: 'unreachable' });
          return;
        }
      } finally {
        clearTimeout(deadline);
      }
      if (Date.now() - startedAt.current > SLOW_AFTER_MS) setSlow(true);
      timer = setTimeout(poll, POLL_INTERVAL_MS);
    };

    setState({ kind: 'pending' });
    poll();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
      inFlight?.abort();
    };
  }, [planId, attempt]);

  // While the plan is being made, back would land on A4 where "Plan my week" can't run again
  // (this week's plan is taken), so hold the screen until there's an answer.
  usePreventRemove(state.kind === 'pending', () => {});

  // Leaves the plan flow for home.
  const close = useCallback(() => router.dismissTo('/'), []);

  const budgetDollars = parseMoney(draft.budget);

  return (
    <ScrollView
      style={styles.screen}
      contentContainerStyle={[
        styles.content,
        { paddingTop: insets.top + 48, paddingBottom: insets.bottom + 16 },
      ]}
    >
      <Image source={mascot} style={styles.mascot} accessibilityIgnoresInvertColors accessible={false} />

      {state.kind === 'pending' ? (
        <>
          <Text style={styles.title} accessibilityRole="header">
            Planning your week
          </Text>
          <Text style={styles.subtitle}>
            {slow
              ? 'This is taking longer than usual. Hang tight, it’s still working.'
              : `This takes about a minute. We’re picking recipes and fitting them${
                  budgetDollars !== null ? ` under $${formatNumber(budgetDollars)}` : ' to your budget'
                }.`}
          </Text>
          <ActivityIndicator style={styles.spinner} color={colors.tomato} size="large" />
        </>
      ) : null}

      {state.kind === 'ready' ? <Ready plan={state.plan} onDone={close} /> : null}

      {state.kind === 'failed' ? (
        <>
          <Text style={styles.title} accessibilityRole="header">
            We couldn’t plan this week
          </Text>
          <Text style={styles.subtitle}>{state.message}</Text>
          <View style={styles.spacer} />
          <View style={styles.actions}>
            <FlowButton label="Change my answers" onPress={() => router.back()} />
            <FlowButton variant="text" label="Back to home" onPress={close} />
          </View>
        </>
      ) : null}

      {state.kind === 'unreachable' ? (
        <>
          <Text style={styles.title} accessibilityRole="header">
            Lost touch with the server
          </Text>
          <Text style={styles.subtitle}>
            Your plan is still being made. Check your connection and we’ll pick up where we left off.
          </Text>
          <View style={styles.spacer} />
          <View style={styles.actions}>
            <FlowButton label="Try again" onPress={() => setAttempt((n) => n + 1)} />
            <FlowButton variant="text" label="Back to home" onPress={close} />
          </View>
        </>
      ) : null}
    </ScrollView>
  );
}

// The week view (A5) and grocery list (A6) come next; until then this sums up the plan.
function Ready({ plan, onDone }: { plan: Plan; onDone: () => void }) {
  const stats = [
    plan.est_total_cents !== null
      ? {
          label: 'Groceries',
          value: `$${centsToDollarText(plan.est_total_cents)}`,
          sub: `of $${centsToDollarText(plan.budget_cents)}`,
        }
      : null,
    plan.avg_kcal !== null ? { label: 'Calories', value: formatNumber(plan.avg_kcal), sub: 'kcal a day' } : null,
    plan.avg_protein_g !== null ? { label: 'Protein', value: `${plan.avg_protein_g} g`, sub: 'a day' } : null,
  ].filter((s): s is { label: string; value: string; sub: string } => s !== null);

  return (
    <>
      <Text style={styles.title} accessibilityRole="header">
        Your week is ready
      </Text>
      <Text style={styles.subtitle}>
        {plan.recipes.length} {plan.recipes.length === 1 ? 'dish' : 'dishes'} across {plan.meals.length} meals.
      </Text>
      {stats.length > 0 ? (
        <View style={styles.stats}>
          {stats.map((s) => (
            <View key={s.label} style={styles.stat}>
              <Text style={styles.statLabel}>{s.label}</Text>
              <Text style={styles.statValue}>{s.value}</Text>
              <Text style={styles.statSub}>{s.sub}</Text>
            </View>
          ))}
        </View>
      ) : null}
      {plan.notes.map((note) => (
        <Text key={note} style={styles.note}>
          {note}
        </Text>
      ))}
      <View style={styles.spacer} />
      <View style={styles.actions}>
        <FlowButton label="Done" onPress={onDone} />
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  content: { flexGrow: 1, paddingHorizontal: 24, alignItems: 'center' },
  mascot: { width: 200, height: 200 },
  title: {
    marginTop: 16,
    fontFamily: fonts.bold,
    fontSize: 28,
    lineHeight: 34,
    letterSpacing: -0.4,
    color: colors.ink,
    textAlign: 'center',
  },
  subtitle: {
    marginTop: 8,
    maxWidth: 320,
    fontFamily: fonts.regular,
    fontSize: 16,
    lineHeight: 23,
    color: colors.inkMuted,
    textAlign: 'center',
  },
  spinner: { marginTop: 32 },
  spacer: { flex: 1, minHeight: 32 },
  actions: { alignSelf: 'stretch', gap: 6 },
  stats: { marginTop: 24, flexDirection: 'row', gap: 10, alignSelf: 'stretch' },
  stat: {
    flex: 1,
    padding: 14,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
  },
  statLabel: { fontFamily: fonts.semiBold, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  statValue: { marginTop: 4, fontFamily: fonts.bold, fontSize: 20, lineHeight: 26, color: colors.ink },
  statSub: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  note: {
    marginTop: 14,
    alignSelf: 'stretch',
    fontFamily: fonts.regular,
    fontSize: 14,
    lineHeight: 20,
    color: colors.inkMuted,
  },
});
