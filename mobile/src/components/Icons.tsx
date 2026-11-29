// Stroke icons for the plan flow, drawn on a 24-unit grid like the designs.
import Svg, { Circle, Path } from 'react-native-svg';

import { colors } from '../theme';

type IconProps = { size?: number; color?: string };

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
