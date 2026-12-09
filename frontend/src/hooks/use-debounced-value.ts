import { useEffect, useState } from 'react'

export function useDebouncedValue<T>(value: T, duration = 250) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), duration)
    return () => window.clearTimeout(timer)
  }, [value, duration])
  return debounced
}
