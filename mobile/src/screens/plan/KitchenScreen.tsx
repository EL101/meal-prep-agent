import { router } from 'expo-router';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import FlowScreen, { FlowButton } from '../../components/FlowScreen';
import { CameraIcon, CloseIcon, PlusIcon, ReceiptIcon, WalletIcon } from '../../components/Icons';
import { ApiError } from '../../lib/api';
import { createScan } from '../../lib/scans';
import { hasKeptItems, isConfirmed, MAX_PHOTOS, photosKey, type KitchenMode } from '../../plan/kitchen';
import { choosePhotos, takePhoto, type PickResult } from '../../plan/pickPhotos';
import { usePlanDraft } from '../../plan/usePlanDraft';
import { colors, fonts } from '../../theme';

// A1: receipt and fridge or pantry photos (up to 5, mixed), or skip and plan from a budget.
// Next uploads the photos and opens A2, which waits for Claude to read them.
export default function KitchenScreen() {
  const { draft, dispatch } = usePlanDraft();
  const { kitchen } = draft;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const mode = kitchen.mode;
  const photoKind = mode === 'fridge' ? 'fridge' : 'receipt';
  const photos = kitchen.photos;
  const room = MAX_PHOTOS - photos.length;

  const add = async (pick: () => Promise<PickResult>) => {
    setError(null);
    try {
      const result = await pick();
      if ('error' in result) setError(result.error);
      else if (result.photos.length) dispatch({ type: 'addPhotos', photos: result.photos });
    } catch {
      setError('Couldn’t open that photo. Try another one.');
    }
  };
  const openCamera = () => add(() => takePhoto(photoKind));
  const openLibrary = () => add(() => choosePhotos(photoKind, room));

  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const setMode = (next: KitchenMode) => {
    // Switching to skip mid-upload would open A2 for photos the user just dropped.
    if (busy) return;
    setError(null);
    dispatch({ type: 'kitchenMode', mode: next });
  };

  // A re-plan opens with the plan's kitchen items; Next reviews them on A2 without a new scan.
  const kept = hasKeptItems(kitchen);
  const keptCount = kept ? (kitchen.items ?? []).filter(isConfirmed).length : 0;

  const next = async () => {
    if (kept) {
      router.push('/plan/items');
      return;
    }
    if (mode === 'skip' || photos.length === 0) {
      router.push('/plan/budget');
      return;
    }
    const key = photosKey(photos);
    if (kitchen.scan?.photosKey === key) {
      router.push('/plan/items');
      return;
    }
    setBusy(true);
    setError(null);
    const replaces = kitchen.scan?.id ?? null;
    try {
      const scan = await createScan(photos.map((p) => ({ uri: p.uri, kind: p.kind })));
      // The user left A1 while it uploaded (Back): don't pull them back into the flow.
      if (!mounted.current) return;
      dispatch({ type: 'scanStarted', scanId: scan.id, photosKey: key, replaces });
      router.push('/plan/items');
    } catch (e) {
      if (!mounted.current) return;
      if (!(e instanceof ApiError)) console.warn('photo upload failed', e);
      setError(
        e instanceof ApiError && e.status !== 401
          ? e.message
          : __DEV__ && e instanceof Error
            ? `Couldn’t upload your photos: ${e.message}`
            : 'Couldn’t upload your photos. Check your connection and try again.',
      );
    } finally {
      if (mounted.current) setBusy(false);
    }
  };

  const scanning = mode !== 'skip';
  let footer: ReactNode;
  if (!scanning) {
    footer = <FlowButton label="Next" onPress={next} />;
  } else if (kept) {
    footer = (
      <>
        <FlowButton label="Next" onPress={next} />
        <FlowButton label="Upload new photos instead" variant="text" onPress={openLibrary} />
      </>
    );
  } else if (photos.length === 0) {
    footer = (
      <>
        <FlowButton label="Open camera" icon={<CameraIcon size={20} color={colors.white} />} onPress={openCamera} />
        <FlowButton label="Upload from photos" variant="text" onPress={openLibrary} />
      </>
    );
  } else {
    footer = (
      <>
        <FlowButton label="Next" onPress={next} busy={busy} />
        {room > 0 ? (
          <FlowButton label="Upload from photos" variant="text" onPress={openLibrary} disabled={busy} />
        ) : null}
      </>
    );
  }

  return (
    <FlowScreen
      step={1}
      onBack={() => (router.canGoBack() ? router.back() : router.replace('/'))}
      title="What’s in your kitchen?"
      subtitle="We’ll plan using your existing groceries."
      footer={footer}
    >
      <View style={styles.options} accessibilityRole="radiogroup">
        <Option
          icon={<ReceiptIcon color={mode === 'receipt' ? colors.link : colors.inkMuted} />}
          title="Scan a receipt"
          tag="Best"
          body="Most accurate. We read the items and what you paid."
          selected={mode === 'receipt'}
          onPress={() => setMode('receipt')}
        />
        <Option
          icon={<CameraIcon color={mode === 'fridge' ? colors.link : colors.inkMuted} />}
          title="Photo of your fridge or pantry"
          body="We’ll spot what we can and ask about the rest."
          selected={mode === 'fridge'}
          onPress={() => setMode('fridge')}
        />
        <Option
          icon={<WalletIcon color={mode === 'skip' ? colors.link : colors.inkMuted} />}
          title="Skip, plan from a budget"
          body="Start as if the kitchen is empty."
          selected={mode === 'skip'}
          onPress={() => setMode('skip')}
        />
      </View>

      {scanning && photos.length > 0 ? (
        <View style={styles.photosBlock}>
          <Text style={styles.photosLabel}>
            Your photos · {photos.length} of {MAX_PHOTOS}
          </Text>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.photoRow}>
            {photos.map((photo, i) => (
              <View key={photo.id} style={styles.photoCell}>
                <Image source={{ uri: photo.uri }} style={styles.thumb} accessibilityIgnoresInvertColors />
                <Pressable
                  onPress={() => dispatch({ type: 'removePhoto', id: photo.id })}
                  disabled={busy}
                  hitSlop={8}
                  accessibilityRole="button"
                  accessibilityLabel={`Remove photo ${i + 1}`}
                  style={styles.remove}
                >
                  <CloseIcon size={14} color={colors.white} />
                </Pressable>
                <Text style={styles.thumbLabel}>{photo.kind === 'receipt' ? 'Receipt' : 'Fridge'}</Text>
              </View>
            ))}
            {room > 0 ? (
              <Pressable
                onPress={openCamera}
                disabled={busy}
                accessibilityRole="button"
                accessibilityLabel={`Take another ${photoKind === 'receipt' ? 'receipt' : 'fridge'} photo`}
                style={({ pressed }) => [styles.addTile, pressed && { backgroundColor: colors.whitePressed }]}
              >
                <PlusIcon size={22} color={colors.inkMuted} />
              </Pressable>
            ) : null}
          </ScrollView>
        </View>
      ) : null}

      {kept ? (
        <View style={styles.keptCard}>
          <Text style={styles.photosLabel}>From this week’s plan · {keptCount} items</Text>
          <Text style={styles.keptBody} numberOfLines={2}>
            {(kitchen.items ?? []).filter(isConfirmed).map((i) => i.name).join(', ')}
          </Text>
          <Text style={styles.keptHint}>Next lets you check them. New photos replace them.</Text>
        </View>
      ) : null}
      {scanning && !kept ? (
        <Text style={styles.hint}>You can add a receipt and fridge photos together.</Text>
      ) : null}
      {error ? (
        <Text style={styles.error} accessibilityLiveRegion="polite">
          {error}
        </Text>
      ) : null}
    </FlowScreen>
  );
}

type OptionProps = {
  icon: ReactNode;
  title: string;
  body: string;
  tag?: string;
  selected: boolean;
  onPress: () => void;
};

function Option({ icon, title, body, tag, selected, onPress }: OptionProps) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="radio"
      accessibilityState={{ checked: selected }}
      style={[styles.card, selected && styles.cardSelected]}
    >
      <View style={[styles.iconBox, selected && { backgroundColor: colors.tomatoTint }]}>{icon}</View>
      <View style={styles.cardText}>
        <View style={styles.cardTitleRow}>
          <Text style={styles.cardTitle}>{title}</Text>
          {tag ? (
            <View style={styles.tag}>
              <Text style={styles.tagText}>{tag}</Text>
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
  photosBlock: { marginTop: 24 },
  photosLabel: { fontFamily: fonts.semiBold, fontSize: 14, lineHeight: 20, color: colors.ink },
  photoRow: { gap: 10, paddingTop: 10, paddingRight: 8 },
  photoCell: { width: 64 },
  thumb: { width: 64, height: 84, borderRadius: 6, backgroundColor: colors.sand },
  thumbLabel: {
    marginTop: 4,
    fontFamily: fonts.regular,
    fontSize: 12,
    lineHeight: 16,
    color: colors.inkMuted,
    textAlign: 'center',
  },
  remove: {
    position: 'absolute',
    top: 4,
    right: 4,
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: 'rgba(58,31,20,0.75)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  addTile: {
    width: 64,
    height: 84,
    borderRadius: 6,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: colors.checkBorder,
    alignItems: 'center',
    justifyContent: 'center',
  },
  keptCard: {
    marginTop: 24,
    padding: 16,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
  },
  keptBody: { marginTop: 4, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.ink },
  keptHint: { marginTop: 6, fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  hint: { marginTop: 16, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  error: { marginTop: 12, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.link },
});
