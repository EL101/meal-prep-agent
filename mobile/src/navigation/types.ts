import type { NavigatorScreenParams } from '@react-navigation/native';

/** The plan flow's own stack: A1 to A4, then the planning screen. */
export type PlanFlowParamList = {
  Kitchen: undefined;
  Budget: undefined;
  Cook: undefined;
  Planning: { planId: string };
};

export type RootStackParamList = {
  SignIn: undefined;
  EmailSignIn: undefined;
  Home: undefined;
  PlanFlow: NavigatorScreenParams<PlanFlowParamList> | undefined;
};

declare global {
  // Types useNavigation() and <Link> app-wide.
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace ReactNavigation {
    // eslint-disable-next-line @typescript-eslint/no-empty-object-type
    interface RootParamList extends RootStackParamList {}
  }
}
