import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light'

// index.html reads the same key before the page is painted.
const KEY = 'theme'
const listeners = new Set<() => void>()

const current = (): Theme => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark')

export function setTheme(theme: Theme) {
  if (theme === 'light') document.documentElement.dataset.theme = 'light'
  else delete document.documentElement.dataset.theme
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    // Storage can be blocked. The choice then lasts until the page is reloaded.
  }
  listeners.forEach((listener) => listener())
}

/** Dark unless this person chose light on this device. The system setting doesn't matter. */
export function useTheme(): Theme {
  return useSyncExternalStore((listener) => {
    listeners.add(listener)
    return () => void listeners.delete(listener)
  }, current)
}
