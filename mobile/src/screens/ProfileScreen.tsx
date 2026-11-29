import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { signOut } from '../auth/providers';
import { useSignedInSession } from '../auth/useSession';
import { getMe, type Me } from '../lib/api';
import { colors, fonts } from '../theme';

// Profile tab: who's signed in, and sign out.
export default function ProfileScreen() {
  const insets = useSafeAreaInsets();
  const session = useSignedInSession();
  const [me, setMe] = useState<Me | null>(null);
  const [failed, setFailed] = useState(false);
  const latest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latest.current;
    setFailed(false);
    try {
      const result = await getMe();
      if (request === latest.current) setMe(result);
    } catch {
      if (request === latest.current) setFailed(true);
    }
  }, []);

  useEffect(() => {
    setMe(null);
    load();
  }, [session.user.id, load]);

  const email = me?.email ?? session.user.email ?? null;

  return (
    <View style={[styles.screen, { paddingTop: insets.top + 24 }]}>
      <Text style={styles.title} accessibilityRole="header">
        Profile
      </Text>
      <View style={styles.card}>
        <Text style={styles.label}>Signed in as</Text>
        {me || email ? (
          <Text style={styles.value}>{email ?? 'your account'}</Text>
        ) : failed ? (
          <Pressable onPress={load} accessibilityRole="button" style={styles.retry}>
            <Text style={styles.link}>Couldn’t load your account. Try again</Text>
          </Pressable>
        ) : (
          <ActivityIndicator color={colors.tomato} style={styles.spinner} />
        )}
      </View>
      <View style={styles.spacer} />
      <Pressable
        onPress={() => {
          signOut().catch(() => {});
        }}
        style={({ pressed }) => [styles.button, { backgroundColor: pressed ? colors.whitePressed : colors.white }]}
        accessibilityRole="button"
      >
        <Text style={styles.buttonText}>Sign out</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream, paddingHorizontal: 24, paddingBottom: 24 },
  title: { fontFamily: fonts.bold, fontSize: 28, lineHeight: 34, letterSpacing: -0.4, color: colors.ink },
  card: {
    marginTop: 18,
    padding: 16,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
  },
  label: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  value: { marginTop: 2, fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink },
  spinner: { marginTop: 6, alignSelf: 'flex-start' },
  retry: { minHeight: 44, justifyContent: 'center' },
  link: { fontFamily: fonts.semiBold, fontSize: 15, color: colors.link },
  spacer: { flex: 1 },
  button: {
    height: 54,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
  },
  buttonText: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.ink },
});
