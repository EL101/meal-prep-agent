// Import each weight on its own so only these three font files ship with the app.
import { DMSans_400Regular } from '@expo-google-fonts/dm-sans/400Regular';
import { DMSans_600SemiBold } from '@expo-google-fonts/dm-sans/600SemiBold';
import { DMSans_700Bold } from '@expo-google-fonts/dm-sans/700Bold';
import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { View } from 'react-native';

import { SessionContext, useSession } from '../auth/useSession';
import { CurrentPlanProvider } from '../plan/useCurrentPlan';
import { colors } from '../theme';

// The root stack. Signed-in and signed-out routes are guarded on the Supabase session, so
// signing in or out swaps between them and a deep link to a guarded route goes to sign-in.
export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts({
    DMSans_400Regular,
    DMSans_600SemiBold,
    DMSans_700Bold,
  });
  const { session, loading } = useSession();

  // Fonts load in a few milliseconds; show the cream background until then.
  // If they fail to load, render anyway so the app falls back to the system font
  // instead of staying on a blank screen.
  if ((!fontsLoaded && !fontError) || loading) {
    return <View style={{ flex: 1, backgroundColor: colors.cream }} />;
  }

  const signedIn = session !== null;

  return (
    <SessionContext.Provider value={session}>
      <CurrentPlanProvider key={session?.user.id ?? 'signed-out'} userId={session?.user.id ?? null}>
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.cream } }}>
        <Stack.Protected guard={signedIn} redirectTo="/sign-in">
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="recipe/[id]" />
          <Stack.Screen name="swap/[mealId]" options={{ presentation: 'modal' }} />
          <Stack.Screen name="plan" />
        </Stack.Protected>
        <Stack.Protected guard={!signedIn} redirectTo="/">
          <Stack.Screen name="sign-in/index" />
          <Stack.Screen name="sign-in/email" />
        </Stack.Protected>
        <Stack.Screen name="auth/callback" />
      </Stack>
      </CurrentPlanProvider>
      <StatusBar style="dark" />
    </SessionContext.Provider>
  );
}
