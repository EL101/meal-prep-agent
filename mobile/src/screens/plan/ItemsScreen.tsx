import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';

import AddPhotosSheet from '../../components/AddPhotosSheet';
import FlowScreen, { FlowButton } from '../../components/FlowScreen';
import { CheckIcon, PlusIcon } from '../../components/Icons';
import { StepButton } from '../../components/Controls';
import ItemEditor from '../../components/ItemEditor';
import { ApiError } from '../../lib/api';
import { createScan, getScan } from '../../lib/scans';
import {
  formatQuantity,
  isConfirmed,
  localId,
  MAX_PHOTOS,
  photosKey,
  scannedFromText,
  stepQuantity,
  unanswered,
  type ItemAnswer,
  type KitchenItem,
  type KitchenPhoto,
} from '../../plan/kitchen';
import { usePlanDraft } from '../../plan/usePlanDraft';
import { colors, fonts } from '../../theme';

const POLL_INTERVAL_MS = 2000;
const POLL_TIMEOUT_MS = 15_000;
const MAX_FAILED_POLLS = 5;
// The found list shows this many before "Show N more".
const COLLAPSED_COUNT = 6;

type ScanState =
  | { kind: 'reading' }
  | { kind: 'ready' }
  // `rescan`: the scan itself failed, so trying again uploads the photos again.
  | { kind: 'failed'; message: string; rescan: boolean };

// A2: confirm, reject or edit what Claude found in the A1 photos. Waits for the scan first.
export default function ItemsScreen() {
  const { draft, dispatch } = usePlanDraft();
  const { kitchen } = draft;
  const scanId = kitchen.scan?.id ?? null;
  const items = kitchen.items;
  const [state, setState] = useState<ScanState>(items ? { kind: 'ready' } : { kind: 'reading' });
  const [attempt, setAttempt] = useState(0);
  const [editing, setEditing] = useState<KitchenItem | 'new' | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    if (items) {
      setState({ kind: 'ready' });
      return;
    }
    if (!scanId) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | undefined;
    let failures = 0;

    const poll = async () => {
      controller = new AbortController();
      const deadline = setTimeout(() => controller?.abort(), POLL_TIMEOUT_MS);
      try {
        const scan = await getScan(scanId, controller.signal);
        if (!active) return;
        failures = 0;
        if (scan.status === 'ready') {
          dispatch({ type: 'scanRead', scanId, items: scan.items });
          setState({ kind: 'ready' });
          return;
        }
        if (scan.status === 'failed') {
          setState({ kind: 'failed', message: scan.error || 'We couldn’t read these photos.', rescan: true });
          return;
        }
      } catch (e) {
        if (!active) return;
        if (e instanceof ApiError && e.status === 404) {
          setState({ kind: 'failed', message: 'These photos are gone. Try again to upload them.', rescan: true });
          return;
        }
        failures += 1;
        if (failures >= MAX_FAILED_POLLS) {
          setState({ kind: 'failed', message: 'Can’t reach the server. Check your connection.', rescan: false });
          return;
        }
      } finally {
        clearTimeout(deadline);
      }
      timer = setTimeout(poll, POLL_INTERVAL_MS);
    };
    setState({ kind: 'reading' });
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
      controller?.abort();
    };
  }, [scanId, items, attempt, dispatch]);

  // Scans the whole photo set again. The list read so far, with the user's answers and edits,
  // stays, and the new scan only adds foods that aren't on it yet.
  const rescan = async (photos: KitchenPhoto[]) => {
    setState({ kind: 'reading' });
    const replaces = scanId;
    try {
      const scan = await createScan(photos.map((p) => ({ uri: p.uri, kind: p.kind })));
      // Ignored if a newer scan started meanwhile; either way, show whichever scan is current.
      dispatch({ type: 'scanStarted', scanId: scan.id, photosKey: photosKey(photos), replaces, keepAll: true });
      setAttempt((n) => n + 1);
    } catch (e) {
      const message = e instanceof ApiError && e.status !== 401 ? e.message : 'Couldn’t upload your photos.';
      setState({ kind: 'failed', message, rescan: true });
    }
  };

  const retry = () => {
    if (state.kind !== 'failed' || !state.rescan) {
      setAttempt((n) => n + 1);
      return;
    }
    rescan(kitchen.photos);
  };

  const room = MAX_PHOTOS - kitchen.photos.length;
  const addPhotos = (picked: KitchenPhoto[]) => {
    setAdding(false);
    // The same cap as the reducer, so the upload matches the photos A1 will show.
    const photos = [...kitchen.photos, ...picked].slice(0, MAX_PHOTOS);
    dispatch({ type: 'addPhotos', photos: picked });
    rescan(photos);
  };

  // Opened without a scan or kept items (a deep link or reload): start from the photos.
  if (!scanId && !items) {
    return (
      <FlowScreen step={2} onBack={() => router.back()} title="Check what we found">
        <Text style={styles.empty}>Add a receipt or fridge photo first.</Text>
        <FlowButton label="Add photos" onPress={() => router.replace('/plan')} />
      </FlowScreen>
    );
  }

  const kinds = kitchen.photos.map((p) => p.kind);
  const thumbs = (
    <View style={styles.thumbs}>
      {kitchen.photos.map((photo) => (
        <Image key={photo.id} source={{ uri: photo.uri }} style={styles.thumb} accessibilityIgnoresInvertColors />
      ))}
      {state.kind === 'ready' && items && room > 0 ? (
        <Pressable
          onPress={() => setAdding(true)}
          accessibilityRole="button"
          accessibilityLabel="Add photos"
          style={({ pressed }) => [styles.addTile, pressed && { backgroundColor: colors.whitePressed }]}
        >
          <PlusIcon size={22} color={colors.inkMuted} />
        </Pressable>
      ) : null}
    </View>
  );

  if (state.kind !== 'ready' || !items) {
    const failed = state.kind === 'failed';
    return (
      <FlowScreen
        step={2}
        onBack={() => router.back()}
        title={failed ? 'We couldn’t read that' : 'Reading your photos'}
        subtitle={failed ? state.message : 'This takes about 20 seconds.'}
        footer={
          failed ? (
            <>
              <FlowButton label="Try again" onPress={retry} />
              <FlowButton
                label="Skip, plan from a budget"
                variant="text"
                onPress={() => {
                  dispatch({ type: 'kitchenMode', mode: 'skip' });
                  router.push('/plan/budget');
                }}
              />
            </>
          ) : undefined
        }
      >
        {thumbs}
        {failed ? null : <ActivityIndicator color={colors.tomato} style={styles.spinner} />}
      </FlowScreen>
    );
  }

  const unsure = items.filter((i) => !i.sure && !i.added);
  const found = items.filter((i) => i.sure || i.added);
  const shown = expanded ? found : found.slice(0, COLLAPSED_COUNT);
  const waiting = unanswered(items).length;
  const answer = (id: string, value: ItemAnswer, changes?: Changes) =>
    dispatch({ type: 'answerItem', id, answer: value, changes });

  return (
    <FlowScreen
      step={2}
      onBack={() => router.back()}
      title="Check what we found"
      // A re-plan's kept items have no photos on this device.
      subtitle={
        kinds.length
          ? scannedFromText(kinds, items.some((i) => i.kept))
          : 'From this week’s plan. Change anything that’s off.'
      }
      footer={
        <>
          {waiting > 0 ? (
            <Text style={styles.footNote}>
              {waiting === 1 ? '1 item you haven’t answered is' : `${waiting} items you haven’t answered are`} left
              out.
            </Text>
          ) : null}
          <FlowButton label="Looks right" onPress={() => router.push('/plan/budget')} />
        </>
      }
    >
      {thumbs}

      {unsure.length > 0 ? (
        <>
          <View style={styles.sectionRow}>
            <View style={styles.dot} />
            <Text style={styles.sectionTitle}>Not sure about these · {unsure.length}</Text>
          </View>
          <View style={styles.card}>
            {unsure.map((item, i) => (
              <View key={item.id}>
                {i > 0 ? <View style={styles.hr} /> : null}
                <UnsureRow item={item} onAnswer={answer} onEdit={() => setEditing(item)} />
              </View>
            ))}
          </View>
        </>
      ) : null}

      <View style={[styles.sectionRow, styles.between]}>
        <Text style={styles.sectionTitle}>
          Found · {found.length} {found.length === 1 ? 'item' : 'items'}
        </Text>
        <Pressable onPress={() => setEditing('new')} hitSlop={8} accessibilityRole="button">
          <Text style={styles.link}>Add item</Text>
        </Pressable>
      </View>
      {found.length === 0 ? (
        <Text style={styles.empty}>
          {unsure.length
            ? 'Nothing else we’re sure about. Add anything we missed.'
            : 'We didn’t spot any food. Add items yourself, or go back and try clearer photos.'}
        </Text>
      ) : (
        <View style={styles.card}>
          {shown.map((item, i) => (
            <View key={item.id}>
              {i > 0 ? <View style={[styles.hr, styles.inset]} /> : null}
              <Pressable
                onPress={() => setEditing(item)}
                accessibilityRole="button"
                accessibilityHint="Edit or remove"
                style={({ pressed }) => [styles.foundRow, pressed && { backgroundColor: colors.whitePressed }]}
              >
                <Text style={styles.foundName} numberOfLines={2}>
                  {item.name}
                </Text>
                <Text style={styles.foundQty}>{formatQuantity(item)}</Text>
              </Pressable>
            </View>
          ))}
          {found.length > COLLAPSED_COUNT ? (
            <>
              <View style={[styles.hr, styles.inset]} />
              <Pressable onPress={() => setExpanded((e) => !e)} accessibilityRole="button" style={styles.foundRow}>
                <Text style={styles.link}>{expanded ? 'Show fewer' : `Show ${found.length - COLLAPSED_COUNT} more`}</Text>
              </Pressable>
            </>
          ) : null}
        </View>
      )}

      <AddPhotosSheet
        visible={adding}
        room={room}
        defaultKind={kitchen.mode === 'fridge' ? 'fridge' : 'receipt'}
        onAdd={addPhotos}
        onCancel={() => setAdding(false)}
      />
      <ItemEditor
        item={editing === 'new' ? null : editing}
        visible={editing !== null}
        onCancel={() => setEditing(null)}
        onSave={(values) => {
          const base: KitchenItem =
            editing && editing !== 'new'
              ? editing
              : { id: localId('item'), note: '', sure: true, answer: null, added: true, ...values };
          // Editing an unsure item means the user has it.
          const saved = { ...base, ...values, answer: isConfirmed(base) ? base.answer : ('have' as const) };
          dispatch({ type: 'saveItem', item: saved });
          setEditing(null);
        }}
        onRemove={
          editing && editing !== 'new'
            ? () => {
                dispatch({ type: 'removeItem', id: editing.id });
                setEditing(null);
              }
            : undefined
        }
      />
    </FlowScreen>
  );
}

type Changes = Partial<Pick<KitchenItem, 'name' | 'quantity'>>;

/** "salsa, pesto or marinara?" */
function choiceTitle(options: string[]): string {
  const text = options.length > 1 ? `${options.slice(0, -1).join(', ')} or ${options[options.length - 1]}` : options[0];
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}?`;
}

/**
 * One "Not sure about these" item, asked the way Claude was unsure: which food it is (a chip per
 * option, or Neither), how much there is or a receipt package's size (a stepper), or whether
 * it's there at all.
 */
function UnsureRow({
  item,
  onAnswer,
  onEdit,
}: {
  item: KitchenItem;
  onAnswer: (id: string, answer: ItemAnswer, changes?: Changes) => void;
  onEdit: () => void;
}) {
  const alternatives = item.alternatives ?? [];
  const options = item.doubt === 'identity' && alternatives.length > 1 ? alternatives : null;
  // A guessed package size is asked like an amount, with the guess in the question.
  const size = item.doubt === 'size' && !!item.unit;
  const amount = item.doubt === 'amount' || size;
  const had = item.answer === 'have';
  const quantity = formatQuantity(item);
  const step = (direction: 1 | -1) =>
    onAnswer(item.id, 'have', { quantity: stepQuantity(item.quantity, item.unit, direction) });

  let title = `${item.name}?`;
  if (options) title = choiceTitle(options);
  else if (size) title = had ? `${item.name}, ${quantity}` : `${item.name}, about ${quantity}?`;
  else if (amount) title = `How much ${item.name}?`;
  // The amount is the question, so the note only gives the detail.
  const detail = amount ? item.note : [options ? '' : quantity, item.note].filter(Boolean).join(', ');

  return (
    <View style={styles.unsure}>
      <Text style={styles.itemTitle}>{title}</Text>
      {detail ? <Text style={styles.itemNote}>{detail}</Text> : null}
      {amount && item.answer !== 'dont' ? (
        <View style={styles.amountRow}>
          <StepButton kind="minus" label={`Less ${item.name}`} onPress={() => step(-1)} size={18} />
          <Text style={styles.amount} accessibilityLiveRegion="polite">
            {quantity || 'Some'}
          </Text>
          <StepButton kind="plus" label={`More ${item.name}`} onPress={() => step(1)} size={18} />
        </View>
      ) : null}
      <View style={styles.chips}>
        {options ? (
          <>
            {options.map((option) => (
              <Chip
                key={option}
                label={option}
                on={had && item.name === option}
                check
                onPress={() => onAnswer(item.id, 'have', { name: option })}
              />
            ))}
            <Chip label="Neither" on={item.answer === 'dont'} onPress={() => onAnswer(item.id, 'dont')} />
          </>
        ) : (
          <>
            <Chip
              label={amount ? 'About right' : 'Have it'}
              on={had}
              check
              onPress={() => onAnswer(item.id, 'have')}
            />
            <Chip label="Don’t have it" on={item.answer === 'dont'} onPress={() => onAnswer(item.id, 'dont')} />
          </>
        )}
        <Chip label="Edit" on={false} onPress={onEdit} />
      </View>
    </View>
  );
}

function Chip({ label, on, check, onPress }: { label: string; on: boolean; check?: boolean; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityState={{ selected: on }}
      style={[styles.chip, on && styles.chipOn]}
    >
      {check && on ? <CheckIcon size={16} color={colors.tomatoTintText} /> : null}
      <Text style={[styles.chipText, on && styles.chipTextOn]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  thumbs: { marginTop: 20, flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  thumb: { width: 64, height: 84, borderRadius: 6, backgroundColor: colors.sand },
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
  spinner: { marginTop: 40 },
  sectionRow: { marginTop: 28, flexDirection: 'row', alignItems: 'center', gap: 8 },
  between: { justifyContent: 'space-between' },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.orange },
  sectionTitle: { fontFamily: fonts.semiBold, fontSize: 14, lineHeight: 20, color: colors.ink },
  link: { fontFamily: fonts.semiBold, fontSize: 14, lineHeight: 20, color: colors.link },
  card: {
    marginTop: 10,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    backgroundColor: colors.white,
    overflow: 'hidden',
  },
  hr: { height: 1, backgroundColor: colors.cardBorder },
  inset: { marginHorizontal: 16 },
  unsure: { paddingVertical: 14, paddingHorizontal: 16 },
  amountRow: { marginTop: 10, flexDirection: 'row', alignItems: 'center', gap: 12 },
  amount: { minWidth: 72, textAlign: 'center', fontFamily: fonts.semiBold, fontSize: 16, color: colors.ink },
  itemTitle: { fontFamily: fonts.semiBold, fontSize: 16, lineHeight: 22, color: colors.ink },
  itemNote: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  chips: { marginTop: 10, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    height: 36,
    paddingHorizontal: 14,
    borderRadius: 18,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: colors.white,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  chipOn: { backgroundColor: colors.tomatoTint, borderColor: colors.tomatoDeep },
  chipText: { fontFamily: fonts.regular, fontSize: 14, color: colors.ink },
  chipTextOn: { fontFamily: fonts.semiBold, color: colors.tomatoTintText },
  foundRow: {
    minHeight: 48,
    paddingVertical: 13,
    paddingHorizontal: 16,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
  },
  foundName: { flex: 1, fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, color: colors.ink },
  foundQty: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  empty: { marginTop: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.inkMuted },
  footNote: {
    marginBottom: 10,
    textAlign: 'center',
    fontFamily: fonts.regular,
    fontSize: 14,
    lineHeight: 20,
    color: colors.inkMuted,
  },
});
