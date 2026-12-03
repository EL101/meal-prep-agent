import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colors, fonts } from '../theme';

const mascot = require('../../assets/mascot.png');

type Props =
  | { kind: 'loading' }
  | { kind: 'error'; message: string; onRetry: () => void }
  | { kind: 'none'; onPlan: () => void; title?: string; subtitle?: string };

/**
 * The Plan and Groceries tabs before there's a plan to show: loading, an error with retry,
 * or the start of the plan flow.
 */
export default function HomeScreen(props: Props) {
  const insets = useSafeAreaInsets();

  return (
    <View style={[styles.screen, { paddingTop: insets.top + 24 }]}>
      {props.kind === 'loading' ? <ActivityIndicator color={colors.tomato} /> : null}

      {props.kind === 'error' ? (
        <>
          <Text style={styles.title} accessibilityRole="header">
            Couldn’t reach Preppy Plate
          </Text>
          <Text style={styles.subtitle}>{props.message}</Text>
          <Pressable onPress={props.onRetry} style={styles.retry} accessibilityRole="button">
            <Text style={styles.link}>Try again</Text>
          </Pressable>
        </>
      ) : null}

      {props.kind === 'none' ? (
        <>
          <Image source={mascot} style={styles.mascot} accessibilityIgnoresInvertColors accessible={false} />
          <Text style={styles.title} accessibilityRole="header">
            {props.title ?? 'Let’s plan your week'}
          </Text>
          <Text style={styles.subtitle}>
            {props.subtitle ?? 'Tell us your budget and how you cook, and we’ll make your meals and grocery list.'}
          </Text>
          <Pressable
            onPress={props.onPlan}
            style={({ pressed }) => [styles.button, { backgroundColor: pressed ? colors.tomatoPressed : colors.tomatoDeep }]}
            accessibilityRole="button"
          >
            <Text style={styles.buttonText}>Plan my week</Text>
          </Pressable>
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.cream,
    paddingHorizontal: 24,
    alignItems: 'center',
    justifyContent: 'center',
  },
  mascot: { width: 160, height: 160 },
  title: {
    marginTop: 12,
    fontFamily: fonts.bold,
    fontSize: 28,
    lineHeight: 36,
    color: colors.ink,
    textAlign: 'center',
  },
  subtitle: {
    marginTop: 8,
    maxWidth: 320,
    fontFamily: fonts.regular,
    fontSize: 16,
    lineHeight: 23,
    color: colors.inkMuted,
    textAlign: 'center',
  },
  retry: { marginTop: 16, minHeight: 44, justifyContent: 'center' },
  link: { fontFamily: fonts.semiBold, fontSize: 15, color: colors.link },
  button: {
    marginTop: 28,
    height: 54,
    borderRadius: 14,
    alignSelf: 'stretch',
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonText: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.white },
});
