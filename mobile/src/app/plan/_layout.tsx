import { Stack } from 'expo-router';

import { PlanDraftProvider } from '../../plan/usePlanDraft';
import { colors } from '../../theme';

// Opening a step by URL (web, deep link) still puts the kitchen step under it, so back works.
export const unstable_settings = { initialRouteName: 'index' };

/**
 * Making a plan: A1 kitchen photos (/plan), A2 check what we found (/plan/items, skipped with
 * "Skip, plan from a budget"), A3 budget and goals, A4 how you cook, then "Planning your week".
 * The draft lives here, so it lasts while the flow is open and every step shares it.
 */
export default function PlanLayout() {
  return (
    <PlanDraftProvider>
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.cream } }}>
        <Stack.Screen name="index" />
        <Stack.Screen name="items" />
        <Stack.Screen name="budget" />
        <Stack.Screen name="cook" />
        <Stack.Screen name="planning" options={{ gestureEnabled: false }} />
      </Stack>
    </PlanDraftProvider>
  );
}
