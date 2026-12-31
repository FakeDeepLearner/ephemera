const HOME = '/messages'

/** Where to go after logging in. Only follows paths inside the app. */
export function returnAddress(next: string | null): string {
  // Browsers read "//" and "/\" as the start of another site's address.
  if (!next?.startsWith('/') || /^\/[/\\]/.test(next)) return HOME
  const url = new URL(next, window.location.origin)
  if (url.origin !== window.location.origin) return HOME
  return url.pathname + url.search
}
