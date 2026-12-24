export function isLoopbackUrl(raw: string, currentOrigin = window.location.origin): boolean {
  const url = new URL(raw, currentOrigin);
  return (
    url.origin === currentOrigin ||
    url.hostname === 'localhost' ||
    url.hostname === '127.0.0.1' ||
    url.hostname === '::1'
  );
}

export function isExternalNavigationUrl(raw: string, currentOrigin = window.location.origin): boolean {
  return !isLoopbackUrl(raw, currentOrigin);
}
