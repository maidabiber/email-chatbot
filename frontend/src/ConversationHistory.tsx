import { useEffect, useMemo, useState } from 'react'
import type { Summary } from './chat'
import { groupHistory } from './history'
import ConversationRow from './ConversationRow'

type Props = {
  chats: Summary[]
  selectedId?: number
  busy: boolean
  onOpen: (id: number) => void
  onRename: (item: Summary) => void
  onDelete: (id: number) => void
}

export default function ConversationHistory({ chats, selectedId, onOpen, ...actions }: Props) {
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    let timer: number
    function refresh() {
      window.clearTimeout(timer)
      const current = new Date()
      setNow(current)
      const next = new Date(current)
      next.setHours(24, 0, 0, 0)
      timer = window.setTimeout(refresh, next.getTime() - current.getTime())
    }
    refresh()
    window.addEventListener('focus', refresh)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [])

  const groups = useMemo(() => groupHistory(chats, now), [chats, now])
  return groups.flatMap(([label, items]) => [
    <h2 key={label}>{label}</h2>,
    ...items.map(item => (
      <ConversationRow key={item.id} item={item} selected={selectedId === item.id}
        onOpen={() => onOpen(item.id)} {...actions} />
    )),
  ])
}
