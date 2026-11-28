import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import FlowScreen, { FlowButton } from '../../components/FlowScreen';
import { CameraIcon, ReceiptIcon, WalletIcon } from '../../components/Icons';
import type { PlanFlowParamList } from '../../navigation/types';
import { colors, fonts } from '../../theme';

type Props = NativeStackScreenProps<PlanFlowParamList, 'Kitchen'>;

// A1. Receipt and fridge scanning (A1, A2) come in a later release, so for now the only way in
// is "Skip, plan from a budget", which goes straight to A3.
export default function KitchenScreen({ navigation }: Props) {
  const skip = () => navigation.navigate('Budget');

  return (
    <FlowScreen
      step={1}
      onBack={() => navigation.getParent()?.goBack()}
      title="What’s in your kitchen?"
      subtitle="We’ll plan using your existing groceries."
      footer={<FlowButton label="Next" onPress={skip} />}
    >
      <View style={styles.options}>
        <Option
          icon={<ReceiptIcon color={colors.inkMuted} />}
          title="Scan a receipt"
          body="Most accurate. We read the items and what you paid."
          disabled
        />
        <Option
          icon={<CameraIcon color={colors.inkMuted} />}
          title="Photo of your fridge or pantry"
          body="We’ll spot what we can and ask about the rest."
          disabled
        />
        <Option
          icon={<WalletIcon color={colors.link} />}
          title="Skip, plan from a budget"
          body="Start as if the kitchen is empty."
          selected
          onPress={skip}
        />
      </View>
    </FlowScreen>
  );
}

type OptionProps = {
  icon: ReactNode;
  title: string;
  body: string;
  selected?: boolean;
  disabled?: boolean;
  onPress?: () => void;
};

function Option({ icon, title, body, selected, disabled, onPress }: OptionProps) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="radio"
      accessibilityState={{ checked: !!selected, disabled }}
      accessibilityHint={disabled ? 'Coming soon' : undefined}
      style={[styles.card, selected && styles.cardSelected, disabled && styles.cardDisabled]}
    >
      <View style={[styles.iconBox, selected && { backgroundColor: colors.tomatoTint }]}>{icon}</View>
      <View style={styles.cardText}>
        <View style={styles.cardTitleRow}>
          <Text style={styles.cardTitle}>{title}</Text>
          {disabled ? (
            <View style={styles.tag}>
              <Text style={styles.tagText}>Coming soon</Text>
            </View>
          ) : null}
        </View>
        <Text style={styles.cardBody}>{body}</Text>
      </View>
      <View style={[styles.radio, selected && styles.radioOn]} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  options: { marginTop: 28, gap: 12 },
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    padding: 16,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
  },
  cardSelected: { borderWidth: 2, borderColor: colors.tomatoDeep, padding: 15 },
  cardDisabled: { opacity: 0.55 },
  iconBox: {
    width: 44,
    height: 44,
    borderRadius: 12,
    backgroundColor: colors.sand,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cardText: { flex: 1 },
  cardTitleRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8 },
  cardTitle: { fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink, flexShrink: 1 },
  cardBody: { marginTop: 2, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  tag: {
    height: 22,
    paddingHorizontal: 8,
    borderRadius: 11,
    justifyContent: 'center',
    backgroundColor: colors.orangeTint,
  },
  tagText: { fontFamily: fonts.semiBold, fontSize: 12, color: colors.orangeTintText },
  radio: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 1.5,
    borderColor: colors.checkBorder,
    backgroundColor: colors.white,
  },
  radioOn: { borderWidth: 6, borderColor: colors.tomatoDeep },
});
