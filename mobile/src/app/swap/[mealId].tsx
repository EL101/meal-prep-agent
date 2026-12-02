import { Redirect, useLocalSearchParams } from 'expo-router';
import { useRef } from 'react';

import { useCurrentPlan } from '../../plan/useCurrentPlan';
import HomeScreen from '../../screens/HomeScreen';
import SwapScreen from '../../screens/SwapScreen';

// /swap/<mealId>: pick a past recipe for a meal of the current plan, opened from the week view.
export default function SwapRoute() {
  const mealId = String(useLocalSearchParams<{ mealId: string }>().mealId ?? '');
  const { state, reload } = useCurrentPlan();
  const shown = useRef(false);
  if (state.kind === 'loading') return <HomeScreen kind="loading" />;
  if (state.kind === 'error') return <HomeScreen kind="error" message={state.message} onRetry={reload} />;
  const meal = state.kind === 'ready' ? state.plan.meals.find((m) => m.id === mealId) : undefined;
  // A swap just replaced this meal, and the screen is closing.
  if (!meal && shown.current) return null;
  // Not in the current plan (an old link, or the week changed): back to the week.
  if (state.kind !== 'ready' || !meal) return <Redirect href="/" />;
  shown.current = true;
  return <SwapScreen plan={state.plan} meal={meal} />;
}
