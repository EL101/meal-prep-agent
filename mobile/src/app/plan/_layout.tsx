import { Stack } from 'expo-router';

import { PlanDraftProvider } from '../../plan/usePlanDraft';
import { colors } from '../../theme';

// Opening a step by URL (web, deep link) still puts the kitchen step under it, so back works.
export const unstable_settings = { initialRouteName: 'index' };

/**
 * Making a plan: A1 kitchen (/plan), A3 budget and goals, A4 how you cook, then "Planning your
 * week". The draft lives here, so it lasts while the flow is open and every step shares it.
 * A2 (check scanned items) joins between the kitchen and budget steps with photo scanning.
 */
export default function PlanLayout() {
  return (
    <PlanDraftProvider>
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.cream } }}>
        <Stack.Screen name="index" />
        <Stack.Screen name="budget" />
        <Stack.Screen name="cook" />
        <Stack.Screen name="planning" options={{ gestureEnabled: false }} />
      </Stack>
    </PlanDraftProvider>
  );
}
