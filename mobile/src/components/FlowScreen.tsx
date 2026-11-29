import type { ReactNode } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colors, fonts } from '../theme';
import { ChevronLeftIcon } from './Icons';

export const TOTAL_STEPS = 4;

type Props = {
  /** 1 to 4; shows "Step n of 4" and the progress bar. */
  step: number;
  onBack: () => void;
  title: string;
  subtitle?: string;
  children: ReactNode;
  /** Pinned under the scrolling content, e.g. the Next button. */
  footer?: ReactNode;
};

/** The frame every plan flow step shares: back, step count, progress, title, content, footer. */
export default function FlowScreen({ step, onBack, title, subtitle, children, footer }: Props) {
  const insets = useSafeAreaInsets();
  return (
    <KeyboardAvoidingView style={styles.screen} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <View style={[styles.header, { paddingTop: insets.top + 10 }]}>
        <View style={styles.headerRow}>
          <Pressable
            onPress={onBack}
            hitSlop={8}
            accessibilityRole="button"
            accessibilityLabel="Back"
            style={styles.back}
          >
            <ChevronLeftIcon />
          </Pressable>
          <Text style={styles.stepText}>
            Step {step} of {TOTAL_STEPS}
          </Text>
          <View style={styles.back} />
        </View>
        <View
          style={styles.progress}
          accessibilityRole="progressbar"
          accessibilityValue={{ min: 0, max: TOTAL_STEPS, now: step }}
        >
          <View style={[styles.progressFill, { width: `${(step / TOTAL_STEPS) * 100}%` }]} />
        </View>
      </View>
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
      >
        <Text style={styles.title} accessibilityRole="header">
          {title}
        </Text>
        {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
        {children}
      </ScrollView>
      {footer ? <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>{footer}</View> : null}
    </KeyboardAvoidingView>
  );
}

/** Full-screen spinner for while the draft's defaults load. */
export function FlowLoading() {
  return (
    <View style={[styles.screen, styles.center]}>
      <ActivityIndicator color={colors.tomato} />
    </View>
  );
}

type ButtonProps = {
  label: string;
  onPress: () => void;
  busy?: boolean;
  disabled?: boolean;
  variant?: 'primary' | 'text';
  icon?: ReactNode;
};

export function FlowButton({ label, onPress, busy, disabled, variant = 'primary', icon }: ButtonProps) {
  if (variant === 'text') {
    return (
      <Pressable onPress={onPress} disabled={disabled} style={styles.textButton} accessibilityRole="button">
        <Text style={styles.textButtonLabel}>{label}</Text>
      </Pressable>
    );
  }
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || busy}
      accessibilityRole="button"
      accessibilityState={{ disabled: disabled || busy, busy }}
      style={({ pressed }) => [
        styles.button,
        { backgroundColor: pressed ? colors.tomatoPressed : colors.tomatoDeep },
        (disabled || busy) && styles.dimmed,
      ]}
    >
      {busy ? <ActivityIndicator color={colors.white} /> : icon}
      <Text style={styles.buttonLabel}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  center: { alignItems: 'center', justifyContent: 'center' },
  header: { paddingHorizontal: 24 },
  headerRow: { height: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  stepText: { fontFamily: fonts.semiBold, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  progress: {
    marginTop: 6,
    height: 4,
    borderRadius: 2,
    backgroundColor: colors.track,
    overflow: 'hidden',
  },
  progressFill: { height: '100%', borderRadius: 2, backgroundColor: colors.orange },
  scroll: { flex: 1 },
  content: { paddingHorizontal: 24, paddingTop: 28, paddingBottom: 24 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4, color: colors.ink },
  subtitle: { marginTop: 8, fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.inkMuted },
  footer: { paddingHorizontal: 24, paddingTop: 12, backgroundColor: colors.cream },
  button: {
    height: 54,
    borderRadius: 14,
    flexDirection: 'row',
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonLabel: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.white },
  dimmed: { opacity: 0.6 },
  textButton: { height: 44, alignItems: 'center', justifyContent: 'center' },
  textButtonLabel: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.link },
});
