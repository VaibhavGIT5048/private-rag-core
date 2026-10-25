// The workspace used to keep a small copy of itself on this device (the
// catalog: workspaces, folders, file names) so it could open while a
// sleeping server woke. The server no longer sleeps and the copy is no
// longer written; this only removes copies left from before, on sign-out
// and when the workspace opens, so no file names stay behind.

const PREFIX = 'citely.snapshot.v1.';

const store = () => { try { return globalThis.localStorage ?? null; } catch { return null; } };

export function clearSnapshots(storage = store()) {
  try {
    for (let i = storage.length - 1; i >= 0; i--) {
      const key = storage.key(i);
      if (key && key.startsWith(PREFIX)) storage.removeItem(key);
    }
  } catch { /* nothing to clear */ }
}
