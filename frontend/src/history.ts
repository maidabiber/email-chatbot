import type { Summary } from './chat'

export function groupHistory(chats: Summary[], now: Date) {
  // Local calendar boundaries also work on days with 23 or 25 hours.
  const midnight = (daysAgo: number) =>
    new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo).getTime()
  const today = midnight(0)
  const yesterday = midnight(1)
  const lastWeek = midnight(7)
  const groups: Record<string, Summary[]> = {
    Today: [],
    Yesterday: [],
    'Previous 7 Days': [],
    Older: [],
  }

  for (const chat of chats) {
    const time = Date.parse(chat.updated_at)
    if (time >= today) groups.Today.push(chat)
    else if (time >= yesterday) groups.Yesterday.push(chat)
    else if (time >= lastWeek) groups['Previous 7 Days'].push(chat)
    else groups.Older.push(chat)
  }
  return Object.entries(groups).filter(([, items]) => items.length > 0)
}
