export const snapshotByteLimit = 256_000;

export async function readSourceSnapshot(file: Pick<File, 'size' | 'arrayBuffer'>) {
  if (file.size > snapshotByteLimit) throw new Error('Choose a UTF-8 file up to 256,000 bytes.');
  const bytes = await file.arrayBuffer();
  try {
    return new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
  } catch {
    throw new Error('Choose a valid UTF-8 text file.');
  }
}
