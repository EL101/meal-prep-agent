import { router } from 'expo-router';

import { useCurrentPlan } from '../../plan/useCurrentPlan';
import HomeScreen from '../../screens/HomeScreen';
import WeekScreen from '../../screens/WeekScreen';

// Home: the week view (A5) when there's a current plan, else the way into the plan flow.
export default function PlanTab() {
  const { state, reload } = useCurrentPlan();
  switch (state.kind) {
    case 'ready':
      return <WeekScreen plan={state.plan} />;
    case 'none':
      return <HomeScreen kind="none" onPlan={() => router.push('/plan')} />;
    case 'error':
      return <HomeScreen kind="error" message={state.message} onRetry={reload} />;
    default:
      return <HomeScreen kind="loading" />;
  }
}
