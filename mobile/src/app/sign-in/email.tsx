import { router } from 'expo-router';

import EmailSignInScreen from '../../screens/EmailSignInScreen';

export default function EmailSignInRoute() {
  return <EmailSignInScreen onBack={() => (router.canGoBack() ? router.back() : router.replace('/sign-in'))} />;
}
