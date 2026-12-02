// Stroke icons for the plan flow, drawn on a 24-unit grid like the designs.
import type { ColorValue } from 'react-native';
import Svg, { Circle, Path } from 'react-native-svg';

import { colors } from '../theme';

type IconProps = { size?: number; color?: ColorValue };

function Icon({ size = 24, color = colors.ink, children }: IconProps & { children: React.ReactNode }) {
  return (
    <Svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      {children}
    </Svg>
  );
}

export const ChevronLeftIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M15 5l-7 7 7 7" />
  </Icon>
);

export const MinusIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M5 12h14" />
  </Icon>
);

export const PlusIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M12 5v14M5 12h14" />
  </Icon>
);

export const CheckIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M5 12.5l4.5 4.5L19 7.5" />
  </Icon>
);

export const CloseIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M6 6l12 12M18 6L6 18" />
  </Icon>
);

export const StoreIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M4 9l1.5-5h13L20 9" />
    <Path d="M4 9h16v2a2.7 2.7 0 01-5.3 0 2.7 2.7 0 01-5.4 0A2.7 2.7 0 014 11z" />
    <Path d="M5.5 13v7h13v-7" />
  </Icon>
);

export const ReceiptIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M6 3h12v18l-3-2-3 2-3-2-3 2z" />
    <Path d="M9 8h6M9 12h6M9 16h4" />
  </Icon>
);

export const CameraIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M4 8h3l2-3h6l2 3h3v11H4z" />
    <Circle cx={12} cy={13} r={3.5} />
  </Icon>
);

export const WalletIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M4 7h14a2 2 0 012 2v9a2 2 0 01-2 2H4z" />
    <Path d="M4 7l11-3v3" />
    <Circle cx={16} cy={13.5} r={1.2} />
  </Icon>
);

export const ChevronRightIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M9 5l7 7-7 7" />
  </Icon>
);

export const ChevronDownIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M5 9l7 7 7-7" />
  </Icon>
);

/** Closed lock: the meal stays when the plan changes. */
export const LockIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M7 11h10a2 2 0 012 2v6a2 2 0 01-2 2H7a2 2 0 01-2-2v-6a2 2 0 012-2z" />
    <Path d="M8 11V8a4 4 0 018 0v3" />
  </Icon>
);

export const UnlockIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M7 11h10a2 2 0 012 2v6a2 2 0 01-2 2H7a2 2 0 01-2-2v-6a2 2 0 012-2z" />
    <Path d="M8 11V8a4 4 0 017.5-2" />
  </Icon>
);

export const CalendarIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M6 5h12a2 2 0 012 2v11a2 2 0 01-2 2H6a2 2 0 01-2-2V7a2 2 0 012-2z" />
    <Path d="M4 10h16M9 3v4M15 3v4" />
  </Icon>
);

export const CartIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M3 4h2l2.4 11h10.2L20 8H6.2" />
    <Circle cx={9} cy={19} r={1.4} />
    <Circle cx={17} cy={19} r={1.4} />
  </Icon>
);

export const ProfileIcon = (p: IconProps) => (
  <Icon {...p}>
    <Circle cx={12} cy={8.5} r={3.5} />
    <Path d="M5 20c1-4 4-5.5 7-5.5s6 1.5 7 5.5" />
  </Icon>
);

export const SnowflakeIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9" />
    <Path d="M9.5 4.5L12 6l2.5-1.5M9.5 19.5L12 18l2.5 1.5" />
  </Icon>
);

export const ClockIcon = (p: IconProps) => (
  <Icon {...p}>
    <Circle cx={12} cy={12} r={8} />
    <Path d="M12 8v4l3 2" />
  </Icon>
);

export const RefreshIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M19 8a7.5 7.5 0 00-13.2-1.5M5 4v3h3" />
    <Path d="M5 16a7.5 7.5 0 0013.2 1.5M19 20v-3h-3" />
  </Icon>
);

/** Two opposite arrows: swap a meal (A5). */
export const SwapIcon = (p: IconProps) => (
  <Icon {...p}>
    <Path d="M7 7h11l-3-3M17 17H6l3 3" />
  </Icon>
);
