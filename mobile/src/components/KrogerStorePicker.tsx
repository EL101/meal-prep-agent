import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiError } from '../lib/api';
import { findKrogerStores, type KrogerStore } from '../lib/scans';
import { colors, fonts } from '../theme';
import { FlowButton } from './FlowScreen';

type Props = {
  /** Set when the draft's store is a picked Kroger location. */
  picked: boolean;
  onPick: (store: KrogerStore) => void;
};

/**
 * A3's "Shop at a Kroger store?" link: find a Kroger-family store by ZIP so the plan can use
 * that store's shelf prices. Other stores keep using receipt and average prices.
 */
export default function KrogerStorePicker({ picked, onPick }: Props) {
  const insets = useSafeAreaInsets();
  const [open, setOpen] = useState(false);
  const [zip, setZip] = useState('');
  const [busy, setBusy] = useState(false);
  const [stores, setStores] = useState<KrogerStore[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Only the latest search may update the list, so a slow earlier one can't overwrite it.
  const latest = useRef(0);

  const search = async () => {
    if (!/^\d{5}$/.test(zip)) {
      setError('Enter a 5-digit ZIP code.');
      return;
    }
    const id = ++latest.current;
    setBusy(true);
    setError(null);
    try {
      const result = await findKrogerStores(zip);
      if (id !== latest.current) return;
      setStores(result.stores);
      if (result.stores.length === 0) setError('No Kroger stores near that ZIP.');
    } catch (e) {
      if (id !== latest.current) return;
      setStores(null);
      setError(e instanceof ApiError && e.status !== 401 ? e.message : 'Couldn’t search right now. Try again.');
    } finally {
      if (id === latest.current) setBusy(false);
    }
  };

  return (
    <>
      <Pressable onPress={() => setOpen(true)} hitSlop={6} accessibilityRole="button" style={styles.linkRow}>
        <Text style={styles.linkHint}>
          {picked ? 'Prices from this Kroger store. ' : 'Shop at a Kroger store? '}
          <Text style={styles.link}>{picked ? 'Change' : 'Find it for live prices'}</Text>
        </Text>
      </Pressable>
      <Modal visible={open} transparent animationType="slide" onRequestClose={() => setOpen(false)}>
        <KeyboardAvoidingView style={styles.backdrop} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <Pressable style={StyleSheet.absoluteFill} onPress={() => setOpen(false)} accessibilityLabel="Close" />
          <View style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
            <Text style={styles.title} accessibilityRole="header">
              Find your Kroger store
            </Text>
            <Text style={styles.body}>Includes Ralphs, Fred Meyer, King Soopers, Harris Teeter and other Kroger stores.</Text>
            <View style={styles.searchRow}>
              <TextInput
                value={zip}
                onChangeText={(t) => setZip(t.replace(/\D/g, '').slice(0, 5))}
                onSubmitEditing={search}
                placeholder="ZIP code"
                placeholderTextColor={colors.inkMuted}
                keyboardType="number-pad"
                inputMode="numeric"
                maxLength={5}
                accessibilityLabel="ZIP code"
                style={styles.field}
              />
              <Pressable
                onPress={search}
                disabled={busy}
                accessibilityRole="button"
                style={({ pressed }) => [styles.searchButton, pressed && { backgroundColor: colors.tomatoPressed }]}
              >
                {busy ? <ActivityIndicator color={colors.white} /> : <Text style={styles.searchText}>Search</Text>}
              </Pressable>
            </View>
            {error ? <Text style={styles.error}>{error}</Text> : null}
            {stores && stores.length > 0 ? (
              <ScrollView style={styles.list}>
                {stores.map((store) => (
                  <Pressable
                    key={store.location_id}
                    onPress={() => {
                      onPick(store);
                      setOpen(false);
                    }}
                    accessibilityRole="button"
                    style={({ pressed }) => [styles.store, pressed && { backgroundColor: colors.whitePressed }]}
                  >
                    <Text style={styles.storeName}>{store.name}</Text>
                    {store.address ? <Text style={styles.storeAddress}>{store.address}</Text> : null}
                  </Pressable>
                ))}
              </ScrollView>
            ) : null}
            <FlowButton label="Cancel" variant="text" onPress={() => setOpen(false)} />
          </View>
        </KeyboardAvoidingView>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  linkRow: { marginTop: 6 },
  linkHint: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  link: { fontFamily: fonts.semiBold, color: colors.link },
  backdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(31,20,16,0.4)' },
  sheet: {
    maxHeight: '85%',
    paddingTop: 24,
    paddingHorizontal: 24,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    backgroundColor: colors.cream,
  },
  title: { fontFamily: fonts.bold, fontSize: 20, lineHeight: 26, color: colors.ink },
  body: { marginTop: 4, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  searchRow: { marginTop: 16, flexDirection: 'row', gap: 10 },
  field: {
    flex: 1,
    height: 54,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    paddingHorizontal: 16,
    fontFamily: fonts.regular,
    fontSize: 16,
    color: colors.ink,
  },
  searchButton: {
    height: 54,
    paddingHorizontal: 20,
    borderRadius: 14,
    backgroundColor: colors.tomatoDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  searchText: { fontFamily: fonts.semiBold, fontSize: 16, color: colors.white },
  error: { marginTop: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.link },
  list: { marginTop: 12 },
  store: {
    paddingVertical: 12,
    paddingHorizontal: 14,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
    marginBottom: 8,
  },
  storeName: { fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink },
  storeAddress: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
});
