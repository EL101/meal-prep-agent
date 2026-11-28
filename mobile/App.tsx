// Import each weight on its own so only these three font files ship with the app.
import { DMSans_400Regular } from '@expo-google-fonts/dm-sans/400Regular';
import { DMSans_600SemiBold } from '@expo-google-fonts/dm-sans/600SemiBold';
import { DMSans_700Bold } from '@expo-google-fonts/dm-sans/700Bold';
import { DefaultTheme, NavigationContainer, type Theme } from '@react-navigation/native';
import { createNativeStackNavigator, type NativeStackScreenProps } from '@react-navigation/native-stack';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import {
  CANCELLED,
  isAppleSignInSupported,
  isGoogleSignInConfigured,
  signInWithApple,
  signInWithGoogle,
  signOut,
} from './src/auth/providers';
import { useSession } from './src/auth/useSession';
import { ApiError, getMe, type Me } from './src/lib/api';
import { config } from './src/lib/config';
import PlanFlowNavigator from './src/navigation/PlanFlowNavigator';
import type { RootStackParamList } from './src/navigation/types';
import EmailSignInScreen from './src/screens/EmailSignInScreen';
import HomeScreen from './src/screens/HomeScreen';
import SignInScreen from './src/screens/SignInScreen';
import { colors } from './src/theme';

const Stack = createNativeStackNavigator<RootStackParamList>();

const navigationTheme: Theme = {
  ...DefaultTheme,
  colors: { ...DefaultTheme.colors, background: colors.cream, primary: colors.tomato, text: colors.ink },
};

export default function App() {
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

  const userId = session?.user.id;

  return (
    <SafeAreaProvider>
      <NavigationContainer theme={navigationTheme}>
        <Stack.Navigator screenOptions={{ headerShown: false }}>
          {userId ? (
            <>
              <Stack.Screen name="Home">{(props) => <SignedInHome {...props} userId={userId} />}</Stack.Screen>
              <Stack.Screen name="PlanFlow" component={PlanFlowNavigator} />
            </>
          ) : (
            <>
              <Stack.Screen name="SignIn" component={SignInRoute} />
              <Stack.Screen name="EmailSignIn" component={EmailSignInRoute} />
            </>
          )}
        </Stack.Navigator>
      </NavigationContainer>
      <StatusBar style="dark" />
    </SafeAreaProvider>
  );
}

function EmailSignInRoute({ navigation }: NativeStackScreenProps<RootStackParamList, 'EmailSignIn'>) {
  return <EmailSignInScreen onBack={() => navigation.goBack()} />;
}

function SignInRoute({ navigation }: NativeStackScreenProps<RootStackParamList, 'SignIn'>) {
  const [appleSupported, setAppleSupported] = useState(false);
  const [busy, setBusy] = useState<'apple' | 'google' | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    isAppleSignInSupported().then(setAppleSupported, () => setAppleSupported(false));
  }, []);

  async function run(provider: 'apple' | 'google', signIn: () => Promise<void | typeof CANCELLED>) {
    setBusy(provider);
    setError(null);
    try {
      await signIn();
      // On success the session listener swaps this screen out; on CANCELLED nothing changes.
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Sign-in didn’t work. Try again.');
    } finally {
      setBusy(null);
    }
  }

  return (
    <SignInScreen
      onApple={appleSupported ? () => run('apple', signInWithApple) : undefined}
      onGoogle={isGoogleSignInConfigured ? () => run('google', signInWithGoogle) : undefined}
      onEmail={() => {
        setError(null);
        navigation.navigate('EmailSignIn');
      }}
      busy={busy}
      error={error}
    />
  );
}

type SignedInHomeProps = NativeStackScreenProps<RootStackParamList, 'Home'> & { userId: string };

function SignedInHome({ navigation, userId }: SignedInHomeProps) {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Only the latest request may update the screen, so a slow /me for a previous account (or an
  // earlier retry) can't overwrite the current one.
  const latestRequest = useRef(0);

  // The first /me call verifies the Supabase token on the backend and creates the user's row.
  const load = useCallback(async () => {
    const request = ++latestRequest.current;
    setError(null);
    try {
      const result = await getMe();
      if (request === latestRequest.current) setMe(result);
    } catch (e) {
      if (request !== latestRequest.current) return;
      if (e instanceof ApiError) {
        setError(
          e.status === 401
            ? 'The server didn’t accept your sign-in. Sign out and try again.'
            : `The server returned an error (${e.status}). Try again in a moment.`,
        );
      } else {
        setError(__DEV__ ? `Couldn’t reach the server at ${config.apiUrl}.` : 'Check your connection and try again.');
      }
    }
  }, []);

  useEffect(() => {
    setMe(null);
    load();
  }, [userId, load]);

  return (
    <HomeScreen
      me={me}
      error={error}
      onRetry={load}
      onPlan={() => navigation.navigate('PlanFlow')}
      onSignOut={() => {
        signOut().catch(() => {});
      }}
    />
  );
}
