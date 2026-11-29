import { router, useLocalSearchParams, usePreventRemove } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { FlowButton } from '../../components/FlowScreen';
import { ApiError } from '../../lib/api';
import { getPlan } from '../../lib/plans';
import { formatNumber, parseMoney } from '../../plan/draft';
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
  | { kind: 'ready' }
  | { kind: 'failed'; message: string }
  | { kind: 'unreachable' };

// "Planning your week" (/plan/planning?id=…): polls GET /plans/{id} every 2 seconds until the
// plan is ready or failed. A ready plan opens the week view on home.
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
          setState({ kind: 'ready' });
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

  // Leaves the plan flow for home, which reads the current plan again when it comes back.
  const close = useCallback(() => router.dismissTo('/'), []);

  useEffect(() => {
    if (state.kind === 'ready') close();
  }, [state.kind, close]);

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

      {state.kind === 'pending' || state.kind === 'ready' ? (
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
});
