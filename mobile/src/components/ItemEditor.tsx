import { useEffect, useState } from 'react';
import { KeyboardAvoidingView, Modal, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { parseQuantity, type KitchenItem } from '../plan/kitchen';
import { colors, fonts } from '../theme';
import { FlowButton } from './FlowScreen';

type Values = Pick<KitchenItem, 'name' | 'quantity' | 'unit'>;

type Props = {
  /** The item being edited, or null to add a new one. */
  item: KitchenItem | null;
  visible: boolean;
  onSave: (values: Values) => void;
  onCancel: () => void;
  /** Shown as "Remove" when editing an existing item. */
  onRemove?: () => void;
};

/** A2's bottom sheet for editing, adding or removing one kitchen item. */
export default function ItemEditor({ item, visible, onSave, onCancel, onRemove }: Props) {
  const insets = useSafeAreaInsets();
  const [name, setName] = useState('');
  const [quantity, setQuantity] = useState('');
  const [unit, setUnit] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!visible) return;
    setName(item?.name ?? '');
    setQuantity(item?.quantity != null ? String(item.quantity) : '');
    setUnit(item?.unit ?? '');
    setError(null);
  }, [visible, item]);

  const save = () => {
    const trimmed = name.split(/\s+/).filter(Boolean).join(' ');
    if (!trimmed) {
      setError('Add a name.');
      return;
    }
    const amount = parseQuantity(quantity);
    if (amount === undefined) {
      setError('Quantity must be a number, like 2 or 1.5.');
      return;
    }
    onSave({ name: trimmed.slice(0, 100), quantity: amount, unit: unit.trim().slice(0, 32) || null });
  };

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onCancel}>
      <KeyboardAvoidingView style={styles.backdrop} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onCancel} accessibilityLabel="Close" />
        <View style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.title} accessibilityRole="header">
            {item ? 'Edit item' : 'Add item'}
          </Text>
          <Text style={styles.label}>Name</Text>
          <TextInput
            value={name}
            onChangeText={setName}
            placeholder="e.g. Chicken thighs"
            placeholderTextColor={colors.inkMuted}
            maxLength={100}
            autoFocus={!item}
            accessibilityLabel="Item name"
            style={styles.field}
          />
          <View style={styles.row}>
            <View style={styles.half}>
              <Text style={styles.label}>Quantity</Text>
              <TextInput
                value={quantity}
                onChangeText={setQuantity}
                placeholder="1.5"
                placeholderTextColor={colors.inkMuted}
                keyboardType="decimal-pad"
                inputMode="decimal"
                maxLength={8}
                accessibilityLabel="Quantity"
                style={styles.field}
              />
            </View>
            <View style={styles.half}>
              <Text style={styles.label}>Unit</Text>
              <TextInput
                value={unit}
                onChangeText={setUnit}
                placeholder="lb, bag, jar"
                placeholderTextColor={colors.inkMuted}
                maxLength={32}
                autoCapitalize="none"
                accessibilityLabel="Unit"
                style={styles.field}
              />
            </View>
          </View>
          {error ? <Text style={styles.error}>{error}</Text> : null}
          <View style={styles.actions}>
            <FlowButton label={item ? 'Save' : 'Add'} onPress={save} />
            {onRemove ? <FlowButton label="Remove" variant="text" onPress={onRemove} /> : null}
            <FlowButton label="Cancel" variant="text" onPress={onCancel} />
          </View>
        </View>
      </KeyboardAvoidingView>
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
  title: { fontFamily: fonts.bold, fontSize: 20, lineHeight: 26, color: colors.ink, marginBottom: 8 },
  label: { marginTop: 12, marginBottom: 6, fontFamily: fonts.regular, fontSize: 12, lineHeight: 16, color: colors.inkMuted },
  field: {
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
  row: { flexDirection: 'row', gap: 12 },
  half: { flex: 1 },
  error: { marginTop: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.link },
  actions: { marginTop: 20 },
});
