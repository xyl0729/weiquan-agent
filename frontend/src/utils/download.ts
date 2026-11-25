/**
 * Trigger a browser download for a Blob and revoke its ObjectURL after a safe delay
 * so Safari/Firefox/WebKit never abort downloads due to synchronous revocation.
 */
export function downloadBlob(
  blob: Blob,
  filename: string,
  revokeDelayMs = 1000
): void {
  const doc =
    typeof window !== 'undefined' && window.document
      ? window.document
      : typeof document !== 'undefined'
        ? document
        : null;
  const urlApi =
    typeof window !== 'undefined' && window.URL
      ? window.URL
      : typeof URL !== 'undefined'
        ? URL
        : null;
  if (!doc || !urlApi || typeof urlApi.createObjectURL !== 'function') {
    return;
  }
  const url = urlApi.createObjectURL(blob);
  const anchor = doc.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  try {
    doc.body.appendChild(anchor);
    anchor.click();
  } finally {
    if (anchor.parentNode) {
      anchor.parentNode.removeChild(anchor);
    }
    setTimeout(() => {
      try {
        urlApi.revokeObjectURL(url);
      } catch {
        // ignore if already revoked or unavailable
      }
    }, revokeDelayMs);
  }
}
