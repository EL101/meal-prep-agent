import { router } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';

import { signOut } from '../auth/providers';
import { useSignedInSession } from '../auth/useSession';
import { ApiError, getMe, type Me } from '../lib/api';
import { config } from '../lib/config';
import HomeScreen from '../screens/HomeScreen';

export default function HomeRoute() {
  const userId = useSignedInSession().user.id;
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
      onPlan={() => router.push('/plan')}
      onSignOut={() => {
        signOut().catch(() => {});
      }}
    />
  );
}
