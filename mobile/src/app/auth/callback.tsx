import { Redirect } from 'expo-router';

// Native Google sign-in returns to preppyplate://auth/callback (src/auth/providers.ts). The auth
// session normally catches that URL itself; if the app is opened with it instead, go home and
// let the session decide between the signed-in and signed-out routes.
export default function AuthCallback() {
  return <Redirect href="/" />;
}
