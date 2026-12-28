import { useEffect, useRef, useState, type FormEvent } from 'react'
import ConversationRow from './ConversationRow'
import ConversationView from './ConversationView'
import { ask, currentUser, listChats, openChat, type Summary, type Conversation, type User } from './chat'

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [status, setStatus] = useState('Checking your session…')
  const [chats, setChats] = useState<Summary[]>([])
  const [chat, setChat] = useState<Conversation | null>(null)
  const [opening, setOpening] = useState(false)
  const [offset, setOffset] = useState(0)
  const [more, setMore] = useState(false)
  const [historyStatus, setHistoryStatus] = useState<'loading' | 'error' | 'ready'>('loading')
  const [retry, setRetry] = useState(0)
  const [menu, setMenu] = useState(false)
  const [text, setText] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const [needsLogin, setNeedsLogin] = useState(false)
  const previousUser = useRef<number | undefined>(undefined)
  const busy = pending || opening
  const hour = new Date().getHours()
  const greeting = hour < 12 ? 'Morning' : hour < 18 ? 'Good afternoon' : 'Good evening'

  useEffect(() => {
    let active = true
    async function refresh() {
      try {
        const account = await currentUser()
        if (!active) return
        setUser(account)
        setStatus('')
      } catch {
        if (!active) return
        setUser(null)
        setStatus('Cannot reach the local API.')
      }
    }
    void refresh()
    window.addEventListener('focus', refresh)
    return () => {
      active = false
      window.removeEventListener('focus', refresh)
    }
  }, [])

  useEffect(() => {
    setChats([])
    setChat(null)
    setOffset(0)
    setMore(false)
    setMenu(false)
    if (previousUser.current !== undefined) setText('')
    previousUser.current = user?.id
    setNeedsLogin(false)
    setError('')
  }, [user?.id])

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [chat?.turns, pending])

  const userId = user?.id
  useEffect(() => {
    if (userId === undefined) return
    const controller = new AbortController()
    setHistoryStatus('loading')
    async function load() {
      try {
        const rows = await listChats(offset, controller.signal)
        const session = await currentUser()
        if (controller.signal.aborted) return
        if (session?.id !== userId) {
          setUser(session)
          return
        }
        setChats(previous => {
          const items = offset ? previous : []
          const known = new Set(items.map(item => item.id))
          return [...items, ...rows.slice(0, 20).filter(item => !known.has(item.id))]
        })
        setMore(rows.length > 20)
        setHistoryStatus('ready')
      } catch {
        if (!controller.signal.aborted) setHistoryStatus('error')
      }
    }
    void load()
    return () => controller.abort()
  }, [userId, offset, retry])

  function deleted(id: number) {
    setChats(items => items.filter(item => item.id !== id))
    if (chat?.id === id) {
      setChat(null)
      setError('')
      setMenu(false)
      input.current?.focus()
    }
  }

  function renamed(updated: Summary) {
    setChats(items => items.map(item => item.id === updated.id ? updated : item))
    setChat(current => current?.id === updated.id ? { ...current, title: updated.title } : current)
  }

  async function select(id: number | null) {
    setNeedsLogin(false)
    setMenu(false)
    setError('')
    if (id === null) {
      setChat(null)
      setText('')
      input.current?.focus()
      return
    }
    setOpening(true)
    try {
      const saved = await openChat(id)
      const account = await currentUser()
      if (account?.id !== userId) {
        setUser(account)
        return
      }
      setChat(saved)
      setText('')
    } catch {
      setError('Could not open this conversation. Please try again.')
    } finally {
      setOpening(false)
      input.current?.focus()
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const question = text.trim()
    if (!question || busy) return
    if (!user) {
      setNeedsLogin(true)
      return
    }
    setPending(true)
    setError('')
    try {
      const session = await currentUser()
      if (session?.id !== user.id) {
        setUser(session)
        setStatus('')
        return
      }
      const { conversationId, turn } = await ask(question, chat?.id)
      const account = await currentUser()
      if (account?.id !== user.id) {
        setUser(account)
        setStatus('')
        return
      }
      const next = {
        id: conversationId,
        title: chat?.title ?? Array.from(question.replace(/\s+/g, ' ')).slice(0, 200).join('').trim(),
        turns: [...(chat?.turns ?? []), turn],
      }
      setChat(next)
      setChats(items => [
        { id: next.id, title: next.title },
        ...items.filter(item => item.id !== next.id),
      ])
      setOffset(0)
      setRetry(value => value + 1)
      setText('')
    } catch (err) {
      setError(err instanceof Error && err.name === 'Error'
        ? err.message : 'Could not reach the server. Please try again.')
    } finally {
      setPending(false)
      input.current?.focus()
    }
  }

  const login = (
    <a className="login" href="http://127.0.0.1:8000/auth/google/login"
      target="_blank" rel="noreferrer">Sign in with Google <span aria-hidden="true">&#8599;</span></a>
  )

  return (
    <div className="screen">
      <button className="menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>
        {menu ? 'Close' : '☰  Conversations'}
      </button>
      <aside className={menu ? 'open' : ''}>
        <button className="new" disabled={busy} onClick={() => select(null)}>
          <span aria-hidden="true">+</span> New conversation
        </button>
        <nav aria-label="Conversations">
          {user && <>
            {chats.length > 0 && <small>Recent conversations</small>}
            {chats.map(item => (
              <ConversationRow key={item.id} item={item} selected={chat?.id === item.id}
                busy={busy || historyStatus === 'loading'} onOpen={() => select(item.id)}
                onRename={renamed} onDelete={deleted} />
            ))}
            {historyStatus === 'loading' && <small role="status">Loading conversations...</small>}
            {historyStatus === 'error' && (
              <button disabled={busy} onClick={() => setRetry(value => value + 1)}>
                Retry loading conversations
              </button>
            )}
            {more && historyStatus === 'ready' && (
              <button disabled={busy} onClick={() => { setOffset(chats.length); setRetry(value => value + 1) }}>Show older chats</button>
            )}
          </>}
        </nav>
        {user ? <div className="profile">
          <span>{user.name.split(/\s+/).map(word => word[0]).slice(0, 2).join('')}</span>
          {user.name}
        </div> : <div className="account">{login}</div>}
      </aside>
      <main>
        <header>
          <span>{chat?.title ?? 'New chat'}</span>
        </header>
        <div className="messages" role="log" aria-label="Chat messages">
          {!chat && !busy && user && <h1>{greeting}, {user.name.split(' ')[0]}.</h1>}
          {!user && !status && !needsLogin && (
            <div className="intro">
              <p className="answer">Sign in to search your emails and PDFs.</p>
              <div className="mobile-login">{login}</div>
            </div>
          )}
          {opening && <p role="status">Opening conversation...</p>}
          {chat && user && !opening && <ConversationView chat={chat} />}
          {pending && user && <>
            <p className="question">{text.trim()}</p>
            <p role="status">Searching your mail…</p>
          </>}
          {status && <p role="status">{status}</p>}
          <div ref={bottom} />
        </div>
        {error && <p role="alert">{error}</p>}
        {needsLogin && !user && (
          <div className="notice" role="status">
            {login} to send this question.
          </div>
        )}
        <form onSubmit={submit}>
          <textarea ref={input} rows={1} aria-label="Ask about your mail" placeholder="Ask about your mail…"
            value={pending ? '' : text} readOnly={busy} maxLength={1000}
            onChange={e => {
              setText(e.target.value)
              setNeedsLogin(false)
            }}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                e.currentTarget.form?.requestSubmit()
              }
            }} />
          <button type="submit" disabled={busy || !text.trim()} aria-label="Send question">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
              <path d="M3 3l19 9-19 9 4-9zM7 12h15" />
            </svg>
          </button>
        </form>
      </main>
    </div>
  )
}
