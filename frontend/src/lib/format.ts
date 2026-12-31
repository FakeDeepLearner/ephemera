export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { dateStyle: 'medium' })
}

export function isPast(iso: string): boolean {
  return new Date(iso).getTime() <= Date.now()
}

export function formatSize(bytes: number): string {
  const units = ['bytes', 'KB', 'MB', 'GB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  if (unit === 0) return bytes === 1 ? '1 byte' : `${bytes} bytes`
  return `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })} ${units[unit]}`
}

/** "3 days left", for a moment that hasn't passed. Further away than two months, the date says more. */
export function formatTimeLeft(iso: string): string {
  const minutes = Math.ceil((new Date(iso).getTime() - Date.now()) / 60_000)
  const [value, unit] =
    minutes < 60 ? [minutes, 'minute'] : minutes < 48 * 60 ? [Math.floor(minutes / 60), 'hour'] : [Math.floor(minutes / 1440), 'day']
  if (unit === 'day' && value > 60) return `Until ${formatDate(iso)}`
  return `${value} ${unit}${value === 1 ? '' : 's'} left`
}

/** How much of the time between two moments is still left, from 0 to 1. */
export function shareLeft(from: string, until: string): number {
  const end = new Date(until).getTime()
  const total = end - new Date(from).getTime()
  return total > 0 ? Math.min(1, Math.max(0, (end - Date.now()) / total)) : 0
}
