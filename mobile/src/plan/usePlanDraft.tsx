import { createContext, useContext, useEffect, useReducer, type Dispatch, type ReactNode } from 'react';

import { getPlanDefaults } from '../lib/plans';
import { draftReducer, initialDraft, type DraftAction, type PlanDraft } from './draft';

type PlanDraftContextValue = { draft: PlanDraft; dispatch: Dispatch<DraftAction> };

const PlanDraftContext = createContext<PlanDraftContextValue | null>(null);

/**
 * Holds the plan flow's draft for as long as the flow is open, so every step reads and writes
 * the same answers. Prefills from the last plan via GET /plans/defaults.
 */
export function PlanDraftProvider({ children }: { children: ReactNode }) {
  const [draft, dispatch] = useReducer(draftReducer, initialDraft);

  useEffect(() => {
    let active = true;
    getPlanDefaults().then(
      (defaults) => active && dispatch({ type: 'loaded', inputs: defaults.inputs }),
      // Without defaults the flow still works; it starts from the first-plan values.
      () => active && dispatch({ type: 'loaded', inputs: null }),
    );
    return () => {
      active = false;
    };
  }, []);

  return <PlanDraftContext.Provider value={{ draft, dispatch }}>{children}</PlanDraftContext.Provider>;
}

export function usePlanDraft(): PlanDraftContextValue {
  const value = useContext(PlanDraftContext);
  if (!value) throw new Error('usePlanDraft must be used inside PlanDraftProvider');
  return value;
}
