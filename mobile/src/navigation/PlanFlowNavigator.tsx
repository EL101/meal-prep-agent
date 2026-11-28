import { createNativeStackNavigator } from '@react-navigation/native-stack';

import { PlanDraftProvider } from '../plan/usePlanDraft';
import BudgetScreen from '../screens/plan/BudgetScreen';
import CookScreen from '../screens/plan/CookScreen';
import KitchenScreen from '../screens/plan/KitchenScreen';
import PlanningScreen from '../screens/plan/PlanningScreen';
import { colors } from '../theme';
import type { PlanFlowParamList } from './types';

const Stack = createNativeStackNavigator<PlanFlowParamList>();

/**
 * Making a plan: A1 kitchen, A3 budget and goals, A4 how you cook, then "Planning your week".
 * The draft lives here, so it lasts while the flow is open and every step shares it.
 * A2 (check scanned items) joins between Kitchen and Budget with photo scanning.
 */
export default function PlanFlowNavigator() {
  return (
    <PlanDraftProvider>
      <Stack.Navigator
        initialRouteName="Kitchen"
        screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.cream } }}
      >
        <Stack.Screen name="Kitchen" component={KitchenScreen} />
        <Stack.Screen name="Budget" component={BudgetScreen} />
        <Stack.Screen name="Cook" component={CookScreen} />
        <Stack.Screen name="Planning" component={PlanningScreen} options={{ gestureEnabled: false }} />
      </Stack.Navigator>
    </PlanDraftProvider>
  );
}
