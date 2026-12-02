import { useEffect, useRef, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { PhotoKind } from '../lib/scans';
import type { KitchenPhoto } from '../plan/kitchen';
import { choosePhotos, takePhoto, type PickResult } from '../plan/pickPhotos';
import { colors, fonts } from '../theme';
import { FlowButton } from './FlowScreen';
import { CameraIcon } from './Icons';

type Props = {
  visible: boolean;
  /** How many more photos fit. */
  room: number;
  /** The kind picked first: the one the user chose on A1. */
  defaultKind: PhotoKind;
  onAdd: (photos: KitchenPhoto[]) => void;
  onCancel: () => void;
};

const KINDS: { kind: PhotoKind; label: string }[] = [
  { kind: 'receipt', label: 'Receipt' },
  { kind: 'fridge', label: 'Fridge or pantry' },
];

/** A2's bottom sheet for adding photos to the scan: what they show, then camera or library. */
export default function AddPhotosSheet({ visible, room, defaultKind, onAdd, onCancel }: Props) {
  const insets = useSafeAreaInsets();
  const [kind, setKind] = useState<PhotoKind>(defaultKind);
  const [error, setError] = useState<string | null>(null);
  // One pick at a time: two picks preparing at once would each scan a stale photo set.
  const picking = useRef(false);

  useEffect(() => {
    if (!visible) return;
    setKind(defaultKind);
    setError(null);
  }, [visible, defaultKind]);

  const pick = async (from: () => Promise<PickResult>) => {
    if (picking.current) return;
    picking.current = true;
    setError(null);
    try {
      const result = await from();
      if ('error' in result) setError(result.error);
      else if (result.photos.length) onAdd(result.photos);
    } catch {
      setError('Couldn’t open that photo. Try another one.');
    } finally {
      picking.current = false;
    }
  };

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onCancel}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onCancel} accessibilityLabel="Close" />
        <View style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.title} accessibilityRole="header">
            Add photos
          </Text>
          <Text style={styles.body}>
            We’ll read {room === 1 ? 'it' : 'them'} and add what we find to your list. You can add{' '}
            {room === 1 ? '1 more photo' : `up to ${room} more photos`}.
          </Text>
          <View style={styles.kinds} accessibilityRole="radiogroup">
            {KINDS.map((k) => {
              const on = kind === k.kind;
              return (
                <Pressable
                  key={k.kind}
                  onPress={() => setKind(k.kind)}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: on }}
                  style={[styles.kind, on && styles.kindOn]}
                >
                  <Text style={[styles.kindText, on && styles.kindTextOn]}>{k.label}</Text>
                </Pressable>
              );
            })}
          </View>
          {error ? <Text style={styles.error}>{error}</Text> : null}
          <View style={styles.actions}>
            <FlowButton
              label="Open camera"
              icon={<CameraIcon size={20} color={colors.white} />}
              onPress={() => pick(() => takePhoto(kind))}
            />
            <FlowButton label="Choose from photos" variant="text" onPress={() => pick(() => choosePhotos(kind, room))} />
            <FlowButton label="Cancel" variant="text" onPress={onCancel} />
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(31,20,16,0.4)' },
  sheet: {
    paddingTop: 24,
    paddingHorizontal: 24,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    backgroundColor: colors.cream,
  },
  title: { fontFamily: fonts.bold, fontSize: 20, lineHeight: 26, color: colors.ink },
  body: { marginTop: 6, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  kinds: { marginTop: 16, flexDirection: 'row', gap: 8 },
  kind: {
    flex: 1,
    height: 44,
    borderRadius: 22,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    alignItems: 'center',
    justifyContent: 'center',
  },
  kindOn: { backgroundColor: colors.tomatoTint, borderColor: colors.tomatoDeep },
  kindText: { fontFamily: fonts.regular, fontSize: 14, color: colors.ink },
  kindTextOn: { fontFamily: fonts.semiBold, color: colors.tomatoTintText },
  error: { marginTop: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.link },
  actions: { marginTop: 20 },
});
