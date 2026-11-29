import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, fonts } from '../theme';
import { CheckIcon, CloseIcon, MinusIcon, PlusIcon } from './Icons';

type StepButtonProps = {
  kind: 'minus' | 'plus';
  onPress: () => void;
  disabled?: boolean;
  /** Read by screen readers, e.g. "Fewer meals per day". */
  label: string;
  size?: number;
};

/** The round − and + buttons used by steppers. */
export function StepButton({ kind, onPress, disabled, label, size = 20 }: StepButtonProps) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      hitSlop={4}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      style={({ pressed }) => [
        styles.stepButton,
        pressed && { backgroundColor: colors.whitePressed },
        disabled && styles.dimmed,
      ]}
    >
      {kind === 'minus' ? <MinusIcon size={size} /> : <PlusIcon size={size} />}
    </Pressable>
  );
}

type StepperProps = {
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
  /** Names the value for screen readers, e.g. "Meals per day". */
  label: string;
};

/** A whole-number stepper: − value +. */
export function Stepper({ value, min, max, onChange, label }: StepperProps) {
  return (
    <View
      style={styles.stepper}
      accessible
      accessibilityRole="adjustable"
      accessibilityLabel={label}
      accessibilityValue={{ min, max, now: value }}
      accessibilityActions={[{ name: 'increment' }, { name: 'decrement' }]}
      onAccessibilityAction={(e) => {
        if (e.nativeEvent.actionName === 'increment' && value < max) onChange(value + 1);
        if (e.nativeEvent.actionName === 'decrement' && value > min) onChange(value - 1);
      }}
    >
      <StepButton kind="minus" size={18} label={`Fewer: ${label}`} onPress={() => onChange(value - 1)} disabled={value <= min} />
      <Text style={styles.stepperValue}>{value}</Text>
      <StepButton kind="plus" size={18} label={`More: ${label}`} onPress={() => onChange(value + 1)} disabled={value >= max} />
    </View>
  );
}

type ChipProps = {
  label: string;
  selected?: boolean;
  onPress: () => void;
};

/** A toggle chip, checked when selected. */
export function Chip({ label, selected, onPress }: ChipProps) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="checkbox"
      accessibilityState={{ checked: !!selected }}
      style={[styles.chip, selected && styles.chipOn]}
    >
      {selected ? <CheckIcon size={15} color={colors.tomatoTintText} /> : null}
      <Text style={[styles.chipText, selected && { color: colors.tomatoTintText }]}>{label}</Text>
    </Pressable>
  );
}

/** A dark chip with an ×, for a food on the never-include list. */
export function RemovableChip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <Pressable
      onPress={onRemove}
      accessibilityRole="button"
      accessibilityLabel={`Remove ${label}`}
      style={[styles.chip, styles.chipDark]}
    >
      <Text style={[styles.chipText, { color: colors.white }]}>{label}</Text>
      <CloseIcon size={14} color={colors.white} />
    </Pressable>
  );
}

/** A dashed chip, e.g. "+ Add food". */
export function AddChip({ label, onPress, icon }: { label: string; onPress: () => void; icon?: ReactNode }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={[styles.chip, styles.chipDashed]}>
      {icon ?? <PlusIcon size={15} color={colors.inkMuted} />}
      <Text style={[styles.chipText, { color: colors.inkMuted }]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  stepButton: {
    width: 40,
    height: 40,
    borderRadius: 20,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dimmed: { opacity: 0.4 },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  stepperValue: {
    width: 28,
    textAlign: 'center',
    fontFamily: fonts.semiBold,
    fontSize: 18,
    color: colors.ink,
  },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    height: 36,
    paddingHorizontal: 14,
    borderRadius: 18,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
  },
  chipOn: { backgroundColor: colors.tomatoTint, borderColor: colors.tomatoDeep },
  chipDark: { backgroundColor: colors.ink, borderColor: colors.ink },
  chipDashed: { borderStyle: 'dashed' },
  chipText: { fontFamily: fonts.semiBold, fontSize: 14, color: colors.ink },
});
