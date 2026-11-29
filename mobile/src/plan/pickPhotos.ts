// Taking and choosing A1 photos, resized so uploads are small and fit Claude's image limits.
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import { Platform } from 'react-native';

import type { PhotoKind } from '../lib/scans';
import { localId, type KitchenPhoto } from './kitchen';

// Claude reads images at up to about 1568 px on the long edge; more only adds upload time.
const MAX_EDGE = 1568;
const JPEG_QUALITY = 0.75;

export type PickResult = { photos: KitchenPhoto[] } | { error: string };

export async function takePhoto(kind: PhotoKind): Promise<PickResult> {
  if (Platform.OS !== 'web') {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) {
      return { error: 'Allow camera access in Settings to take a photo, or upload one instead.' };
    }
  }
  const result = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
  if (result.canceled) return { photos: [] };
  return { photos: await Promise.all(result.assets.map((a) => prepare(a, kind))) };
}

export async function choosePhotos(kind: PhotoKind, limit: number): Promise<PickResult> {
  if (limit <= 0) return { photos: [] };
  const result = await ImagePicker.launchImageLibraryAsync({
    mediaTypes: ['images'],
    allowsMultipleSelection: limit > 1,
    selectionLimit: limit,
    quality: 1,
  });
  if (result.canceled) return { photos: [] };
  return { photos: await Promise.all(result.assets.slice(0, limit).map((a) => prepare(a, kind))) };
}

async function prepare(asset: ImagePicker.ImagePickerAsset, kind: PhotoKind): Promise<KitchenPhoto> {
  const context = ImageManipulator.manipulate(asset.uri);
  const { width, height } = asset;
  if (width > MAX_EDGE || height > MAX_EDGE) {
    // One side is enough; the other keeps the aspect ratio.
    context.resize(width >= height ? { width: MAX_EDGE } : { height: MAX_EDGE });
  }
  const image = await context.renderAsync();
  const saved = await image.saveAsync({ format: SaveFormat.JPEG, compress: JPEG_QUALITY });
  return { id: localId('photo'), uri: saved.uri, kind };
}
