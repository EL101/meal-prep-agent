import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { ApiError } from '../lib/api';
import { config } from '../lib/config';
import { deviceTimeZone, getCurrentPlan, getQuota, setMealLocked, type Plan, type Quota } from '../lib/plans';

export type CurrentPlanState =
  | { kind: 'loading' }
  | { kind: 'none' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; plan: Plan };

type CurrentPlan = {
  state: CurrentPlanState;
  /** Null until loaded, or when it couldn't be read; the quota line hides then. */
  quota: Quota | null;
  /** Reads the current plan again. Keeps showing the plan it has while it does. */
  reload: () => void;
  toggleLock: (mealId: string) => void;
  /** Set when a lock change didn't save. */
  lockError: string | null;
};

const CurrentPlanContext = createContext<CurrentPlan | null>(null);

/**
 * The signed-in user's current plan (GET /plans/current) and quota, shared by the week view,
 * the grocery list and the recipe screens. Home loads it on open, so a plan whose POST /plans
 * answer was lost still shows up once it's ready.
 */
export function CurrentPlanProvider({ userId, children }: { userId: string | null; children: ReactNode }) {
  const [state, setState] = useState<CurrentPlanState>({ kind: 'loading' });
  const [quota, setQuota] = useState<Quota | null>(null);
  const [lockError, setLockError] = useState<string | null>(null);
  // Only the latest load may update the screen, so a slow answer for an earlier load (or the
  // previous account) can't overwrite a newer one.
  const latest = useRef(0);
  const hasPlan = useRef(false);

  const reload = useCallback(async () => {
    if (!userId) return;
    const request = ++latest.current;
    const tz = deviceTimeZone();
    if (!hasPlan.current) setState({ kind: 'loading' });
    getQuota(tz).then(
      (q) => request === latest.current && setQuota(q),
      () => request === latest.current && setQuota(null),
    );
    try {
      const plan = await getCurrentPlan(tz);
      if (request !== latest.current) return;
      hasPlan.current = true;
      setState({ kind: 'ready', plan });
    } catch (e) {
      if (request !== latest.current) return;
      if (e instanceof ApiError && e.status === 404) {
        hasPlan.current = false;
        setState({ kind: 'none' });
        return;
      }
      // A failed background refresh keeps the plan on screen.
      if (hasPlan.current) return;
      setState({ kind: 'error', message: loadErrorMessage(e) });
    }
  }, [userId]);

  useEffect(() => {
    hasPlan.current = false;
    setQuota(null);
    setLockError(null);
    reload();
  }, [reload]);

  const toggleLock = useCallback(
    (mealId: string) => {
      if (state.kind !== 'ready') return;
      const plan = state.plan;
      const meal = plan.meals.find((m) => m.id === mealId);
      if (!meal) return;
      const locked = !meal.locked;
      const withLock = (p: Plan, value: boolean): Plan => ({
        ...p,
        meals: p.meals.map((m) => (m.id === mealId ? { ...m, locked: value } : m)),
      });
      setLockError(null);
      // Show the change at once; put it back if the server doesn't take it.
      setState({ kind: 'ready', plan: withLock(plan, locked) });
      setMealLocked(plan.id, mealId, locked).catch(() => {
        setState((s) => (s.kind === 'ready' && s.plan.id === plan.id ? { kind: 'ready', plan: withLock(s.plan, !locked) } : s));
        setLockError(locked ? 'Couldn’t lock that meal. Try again.' : 'Couldn’t unlock that meal. Try again.');
      });
    },
    [state],
  );

  // Stable across renders: the tabs layout runs it from useFocusEffect, so a new function on
  // every state change would re-run the effect, reload, change state, and loop forever.
  const refresh = useCallback(() => void reload(), [reload]);

  const value = useMemo(
    () => ({ state, quota, reload: refresh, toggleLock, lockError }),
    [state, quota, refresh, toggleLock, lockError],
  );
  return <CurrentPlanContext.Provider value={value}>{children}</CurrentPlanContext.Provider>;
}

export function useCurrentPlan(): CurrentPlan {
  const value = useContext(CurrentPlanContext);
  if (!value) throw new Error('useCurrentPlan must be used inside CurrentPlanProvider');
  return value;
}

function loadErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    return e.status === 401
      ? 'The server didn’t accept your sign-in. Sign out and try again.'
      : `The server returned an error (${e.status}). Try again in a moment.`;
  }
  return __DEV__ ? `Couldn’t reach the server at ${config.apiUrl}.` : 'Check your connection and try again.';
}
