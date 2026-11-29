import { router } from 'expo-router';

import { useCurrentPlan } from '../../plan/useCurrentPlan';
import GroceriesScreen from '../../screens/GroceriesScreen';
import HomeScreen from '../../screens/HomeScreen';

export default function GroceriesTab() {
  const { state, reload } = useCurrentPlan();
  switch (state.kind) {
    case 'ready':
      return <GroceriesScreen plan={state.plan} />;
    case 'none':
      return (
        <HomeScreen
          kind="none"
          title="No grocery list yet"
          subtitle="Plan your week and your shopping list shows up here, sorted by aisle."
          onPlan={() => router.push('/plan')}
        />
      );
    case 'error':
      return <HomeScreen kind="error" message={state.message} onRetry={reload} />;
    default:
      return <HomeScreen kind="loading" />;
  }
}
