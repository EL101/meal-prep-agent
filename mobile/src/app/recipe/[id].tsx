import { Redirect, useLocalSearchParams } from 'expo-router';

import { useCurrentPlan } from '../../plan/useCurrentPlan';
import HomeScreen from '../../screens/HomeScreen';
import RecipeScreen from '../../screens/RecipeScreen';

// /recipe/<id>: a dish from the current plan, opened from the week view.
export default function RecipeRoute() {
  const id = String(useLocalSearchParams<{ id: string }>().id ?? '');
  const { state, reload } = useCurrentPlan();
  if (state.kind === 'loading') return <HomeScreen kind="loading" />;
  if (state.kind === 'error') return <HomeScreen kind="error" message={state.message} onRetry={reload} />;
  const recipe = state.kind === 'ready' ? state.plan.recipes.find((r) => r.id === id) : undefined;
  // Not in the current plan (an old link, or the week was re-planned): back to the week.
  if (state.kind !== 'ready' || !recipe) return <Redirect href="/" />;
  return <RecipeScreen plan={state.plan} recipe={recipe} />;
}
