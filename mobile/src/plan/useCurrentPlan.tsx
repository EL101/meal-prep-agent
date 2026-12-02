import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { ApiError } from '../lib/api';
import { config } from '../lib/config';
import {
  deviceTimeZone,
  getCurrentPlan,
  getQuota,
  setMealLocked,
  swapMeal as postSwap,
  type Plan,
  type Quota,
} from '../lib/plans';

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
  /** Resolves once every lock change in flight has been saved (or has failed and rolled back). */
  flushLocks: () => Promise<void>;
  /**
   * Swaps a meal's dish for a past recipe and shows the re-priced plan. Rejects with the
   * ApiError when the swap is blocked or fails; the plan on screen is then unchanged.
   */
  swapMeal: (mealId: string, recipeId: string) => Promise<void>;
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
  // Lock changes, so a refresh can't undo one made while it was loading and a second press on
  // a meal waits for the first to save. `edits` holds the newest lock value per meal and when
  // it was made; `saving` the requests in flight.
  const edits = useRef(new Map<string, { locked: boolean; seq: number }>());
  const saving = useRef(new Map<string, Promise<void>>());
  const seq = useRef(0);

  const reload = useCallback(async () => {
    if (!userId) return;
    const request = ++latest.current;
    const startedAt = ++seq.current;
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
      // The server may have read the plan before a lock change made during this request
      // saved, so keep those changes on top of what it sent.
      const newer = [...edits.current].filter(([, e]) => e.seq > startedAt);
      const merged =
        newer.length === 0
          ? plan
          : { ...plan, meals: plan.meals.map((m) => {
              const edit = newer.find(([id]) => id === m.id)?.[1];
              return edit ? { ...m, locked: edit.locked } : m;
            }) };
      setState({ kind: 'ready', plan: merged });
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
    edits.current.clear();
    setQuota(null);
    setLockError(null);
    reload();
  }, [reload]);

  const toggleLock = useCallback(
    (mealId: string) => {
      if (state.kind !== 'ready') return;
      // One save at a time per meal, so a failed one can't roll back over a later press.
      if (saving.current.has(mealId)) return;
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
      edits.current.set(mealId, { locked, seq: ++seq.current });
      const save = setMealLocked(plan.id, mealId, locked)
        .then(() => undefined)
        .catch(() => {
          edits.current.set(mealId, { locked: !locked, seq: ++seq.current });
          setState((s) => (s.kind === 'ready' && s.plan.id === plan.id ? { kind: 'ready', plan: withLock(s.plan, !locked) } : s));
          setLockError(locked ? 'Couldn’t lock that meal. Try again.' : 'Couldn’t unlock that meal. Try again.');
        })
        .finally(() => {
          saving.current.delete(mealId);
        });
      saving.current.set(mealId, save);
    },
    [state],
  );

  // Stable across renders: the tabs layout runs it from useFocusEffect, so a new function on
  // every state change would re-run the effect, reload, change state, and loop forever.
  const refresh = useCallback(() => void reload(), [reload]);

  const flushLocks = useCallback(async () => {
    await Promise.all([...saving.current.values()]);
  }, []);

  const swapMeal = useCallback(
    async (mealId: string, recipeId: string) => {
      if (state.kind !== 'ready') return;
      const planId = state.plan.id;
      // The swap keeps the locks saved on the server, so let any lock just pressed land.
      await flushLocks();
      const plan = await postSwap(planId, mealId, recipeId);
      // The swap made new meals, so older lock edits no longer point at anything.
      edits.current.clear();
      setLockError(null);
      setState((s) => (s.kind === 'ready' && s.plan.id === planId ? { kind: 'ready', plan } : s));
      // Supersedes any load in flight, which may have read the plan before the swap, and
      // reads the quota again, which that load's answer would have set.
      void reload();
    },
    [state, flushLocks, reload],
  );

  const value = useMemo(
    () => ({ state, quota, reload: refresh, toggleLock, lockError, flushLocks, swapMeal }),
    [state, quota, refresh, toggleLock, lockError, flushLocks, swapMeal],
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
