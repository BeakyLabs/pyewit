/** Reject disguised and animated files before giving the browser a blob URL. */
export async function staticImage(blob: Blob) {
  const buffer = await blob.arrayBuffer();
  const view = new DataView(buffer);
  if (blob.type === "image/jpeg") return view.getUint16(0) === 0xffd8;
  if (blob.type === "image/webp") {
    return (
      view.getUint32(0) === 0x52494646 &&
      view.getUint32(8) === 0x57454250 &&
      (view.getUint32(12) !== 0x56503858 || (view.getUint8(20) & 2) === 0)
    );
  }
  if (view.getBigUint64(0) !== 0x89504e470d0a1a0an) return false;
  // APNG requires acTL before the first IDAT.
  for (
    let offset = 8;
    offset + 8 <= view.byteLength;
    offset += 12 + view.getUint32(offset)
  ) {
    const kind = view.getUint32(offset + 4);
    if (kind === 0x6163544c) return false;
    if (kind === 0x49444154) return true;
  }
  return false;
}
