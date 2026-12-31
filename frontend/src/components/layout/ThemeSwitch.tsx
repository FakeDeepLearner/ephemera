import { MoonIcon, SunIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { setTheme, useTheme } from '@/lib/theme'

export function ThemeSwitch() {
  const isDark = useTheme() === 'dark'
  const label = isDark ? 'Use the light theme' : 'Use the dark theme'
  return (
    <Button variant="ghost" size="icon" title={label} aria-label={label} onClick={() => setTheme(isDark ? 'light' : 'dark')}>
      {isDark ? <SunIcon /> : <MoonIcon />}
    </Button>
  )
}
