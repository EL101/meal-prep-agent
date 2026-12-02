import { useGlobalSearchParams } from 'expo-router';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useReducer,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
} from 'react';

import { getPlan, getPlanDefaults } from '../lib/plans';
import { draftReducer, initialDraft, type DraftAction, type PlanDraft } from './draft';

type PlanDraftContextValue = {
  draft: PlanDraft;
  dispatch: Dispatch<DraftAction>;
  /** After a re-plan's plan failed to load: try loading it again. */
  retryLoad: () => void;
  /** After a re-plan's plan failed to load: make a new plan from the usual defaults instead. */
  startNewPlan: () => void;
};

const PlanDraftContext = createContext<PlanDraftContextValue | null>(null);

/**
 * Holds the plan flow's draft for as long as the flow is open, so every step reads and writes
 * the same answers. Prefills from the last plan via GET /plans/defaults, or, when opened by
 * Re-plan (`/plan?replan=<plan id>`), with every answer of that plan, kitchen items included.
 */
export function PlanDraftProvider({ children }: { children: ReactNode }) {
  const [draft, dispatch] = useReducer(draftReducer, initialDraft);
  const params = useGlobalSearchParams<{ replan?: string }>();
  // Read once: the param belongs to the first screen and is gone on later steps.
  const replanOf = useRef(typeof params.replan === 'string' && params.replan ? params.replan : null).current;

  const [attempt, setAttempt] = useState(0);
  const [asNewPlan, setAsNewPlan] = useState(false);

  useEffect(() => {
    let active = true;
    const loadDefaults = () =>
      getPlanDefaults().then(
      (defaults) => active && dispatch({ type: 'loaded', inputs: defaults.inputs }),
      // Without defaults the flow still works; it starts from the first-plan values.
      () => active && dispatch({ type: 'loaded', inputs: null }),
    );
    if (replanOf && !asNewPlan) {
      getPlan(replanOf).then(
        (plan) => active && dispatch({ type: 'loadedPlan', plan }),
        // Can't load it: the screens offer to try again, or to make a new plan instead. Never
        // a new plan silently, which would drop the re-plan's locked meals.
        () => active && dispatch({ type: 'loadFailed' }),
      );
    } else {
      loadDefaults();
    }
    return () => {
      active = false;
    };
  }, [replanOf, attempt, asNewPlan]);

  const retryLoad = useCallback(() => {
    dispatch({ type: 'reload' });
    setAttempt((n) => n + 1);
  }, []);
  const startNewPlan = useCallback(() => {
    dispatch({ type: 'reload' });
    setAsNewPlan(true);
  }, []);

  return (
    <PlanDraftContext.Provider value={{ draft, dispatch, retryLoad, startNewPlan }}>
      {children}
    </PlanDraftContext.Provider>
  );
}

export function usePlanDraft(): PlanDraftContextValue {
  const value = useContext(PlanDraftContext);
  if (!value) throw new Error('usePlanDraft must be used inside PlanDraftProvider');
  return value;
}
