import { useFocusEffect } from 'expo-router';
import { Tabs } from 'expo-router/tabs';
import { useCallback } from 'react';

import { CalendarIcon, CartIcon, ProfileIcon } from '../../components/Icons';
import { useCurrentPlan } from '../../plan/useCurrentPlan';
import { colors, fonts } from '../../theme';

/**
 * The signed-in app: Plan (A5, or the start of the plan flow), Groceries (A6) and Profile.
 * Coming back here from the plan flow or a recipe reads the current plan again, so a new or
 * re-planned week shows up without a restart.
 */
export default function TabsLayout() {
  const { reload } = useCurrentPlan();
  useFocusEffect(
    useCallback(() => {
      reload();
    }, [reload]),
  );

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        sceneStyle: { backgroundColor: colors.cream },
        tabBarActiveTintColor: colors.link,
        tabBarInactiveTintColor: colors.lockOff,
        tabBarStyle: { backgroundColor: colors.tabBar, borderTopColor: colors.cardBorder },
        tabBarLabelStyle: { fontFamily: fonts.semiBold, fontSize: 11 },
      }}
    >
      <Tabs.Screen
        name="index"
        options={{ title: 'Plan', tabBarIcon: ({ color, size }) => <CalendarIcon color={color} size={size} /> }}
      />
      <Tabs.Screen
        name="groceries"
        options={{ title: 'Groceries', tabBarIcon: ({ color, size }) => <CartIcon color={color} size={size} /> }}
      />
      <Tabs.Screen
        name="profile"
        options={{ title: 'Profile', tabBarIcon: ({ color, size }) => <ProfileIcon color={color} size={size} /> }}
      />
    </Tabs>
  );
}
