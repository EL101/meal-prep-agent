import { router } from 'expo-router';

import { usePlanDraft } from '../plan/usePlanDraft';
import FlowScreen, { FlowButton } from './FlowScreen';

/** A re-plan whose plan couldn't load: try again, or make a new plan instead (no locked meals). */
export default function DraftLoadFailed({ step }: { step: number }) {
  const { retryLoad, startNewPlan } = usePlanDraft();
  return (
    <FlowScreen
      step={step}
      onBack={() => router.back()}
      title="Couldn’t load your plan"
      subtitle={
        'We need this week’s plan to re-plan it and keep your locked meals. Check your connection ' +
        'and try again.'
      }
      footer={
        <>
          <FlowButton label="Try again" onPress={retryLoad} />
          <FlowButton label="Make a new plan instead" variant="text" onPress={startNewPlan} />
        </>
      }
    >
      {null}
    </FlowScreen>
  );
}
