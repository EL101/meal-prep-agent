// Preppy Plate colors and type: tomato red, orange and warm cream, set in DM Sans.

export const colors = {
  cream: '#FCF3E4',
  ink: '#3A1F14',
  inkMuted: '#6E5A4E',
  tomato: '#E52A20',
  tomatoDeep: '#D8281E',
  tomatoPressed: '#B8211A',
  link: '#C4261C',
  orange: '#F28A2E',
  border: '#E6D6BE',
  white: '#FFFFFF',
  black: '#1F1410',
  blackPressed: '#3A2A22',
  whitePressed: '#F5EDE1',
  // Plan flow surfaces, from the Plan flow designs (direction A).
  cardBorder: '#EFE2CC',
  track: '#EADBC4',
  checkBorder: '#D9C6A8',
  tomatoTint: '#FDE3DA',
  tomatoTintText: '#9E1E15',
  orangeTint: '#FDE7CF',
  orangeTintText: '#9A4A0B',
  sand: '#F6EADA',
  // Week view and tab bar, from the A5 and A6 designs.
  lockOff: '#9C8A7E',
  tabBar: '#FFFBF4',
} as const;

// Font family names match the keys loaded with useFonts in src/app/_layout.tsx.
export const fonts = {
  regular: 'DMSans_400Regular',
  semiBold: 'DMSans_600SemiBold',
  bold: 'DMSans_700Bold',
} as const;
