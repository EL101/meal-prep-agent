import { router } from 'expo-router';
import { useEffect, useState } from 'react';

import {
  CANCELLED,
  isAppleSignInSupported,
  isGoogleSignInConfigured,
  signInWithApple,
  signInWithGoogle,
} from '../../auth/providers';
import SignInScreen from '../../screens/SignInScreen';

export default function SignInRoute() {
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
      // On success the root layout's session guard swaps to the signed-in routes; on CANCELLED
      // nothing changes.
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
        router.push('/sign-in/email');
      }}
      busy={busy}
      error={error}
    />
  );
}
