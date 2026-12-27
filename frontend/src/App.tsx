import { useEffect, useRef, useState, type FormEvent } from 'react'
import ConversationView from './ConversationView'
import { ask, currentUser, example, type Conversation, type User } from './chat'

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [status, setStatus] = useState('Checking your session…')
  const [chats, setChats] = useState<Conversation[]>([])
  const [selected, setSelected] = useState<string | null>(example.id)
  const [menu, setMenu] = useState(false)
  const [text, setText] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const chat = selected === example.id ? example : chats.find(item => item.id === selected)
  const hour = new Date().getHours()
  const greeting = hour < 12 ? 'Morning' : hour < 18 ? 'Good afternoon' : 'Good evening'

  useEffect(() => {
    let active = true
    async function refresh() {
      try {
        const account = await currentUser()
        if (!active) return
        setUser(account)
        setStatus(account ? '' : 'Sign in to ask about your mail.')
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
    setSelected(example.id)
    setText('')
    setError('')
  }, [user?.id])

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [chat, pending])

  function select(id: string | null) {
    setSelected(id)
    setMenu(false)
    setError('')
    setText('')
    input.current?.focus()
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const question = text.trim()
    if (!question || pending || !user) return
    setPending(true)
    setError('')
    try {
      const session = await currentUser()
      if (session?.id !== user.id) {
        setUser(session)
        setStatus(session ? '' : 'Sign in to ask about your mail.')
        return
      }
      const result = await ask(question)
      const account = await currentUser()
      if (account?.id !== user.id) {
        setUser(account)
        setStatus(account ? '' : 'Sign in to ask about your mail.')
        return
      }
      const existing = chat?.id !== example.id ? chat : undefined
      const next = {
        id: existing?.id ?? crypto.randomUUID(),
        turns: [...(existing?.turns ?? []), result],
      }
      setChats(items => [next, ...items.filter(item => item.id !== next.id)])
      setSelected(next.id)
      setText('')
    } catch {
      setError('Could not get an answer. Check your session and try again.')
    } finally {
      setPending(false)
      input.current?.focus()
    }
  }

  return (
    <div className="screen">
      <button className="menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>
        {menu ? 'Close' : '☰  Conversations'}
      </button>
      <aside className={menu ? 'open' : ''}>
        <button className="new" disabled={pending} onClick={() => select(null)}>
          <span aria-hidden="true">+</span> New conversation
        </button>
        <nav aria-label="Conversations">
          <small>Example</small>
          <button aria-current={selected === example.id} disabled={pending}
            onClick={() => select(example.id)}>Friday’s workshop</button>
          {chats.length > 0 && <small>This session</small>}
          {chats.map(item => (
            <button key={item.id} aria-current={selected === item.id} disabled={pending}
              onClick={() => select(item.id)}>{item.turns[0].question}</button>
          ))}
        </nav>
        {user && <div className="profile">
          <span>{user.name.split(/\s+/).map(word => word[0]).slice(0, 2).join('')}</span>
          {user.name}
        </div>}
      </aside>
      <main>
        <div className="messages">
          <h1>{user ? greeting + ', ' + user.name.split(' ')[0] + '.' : 'Welcome.'}</h1>
          {chat ? <ConversationView chat={chat} /> : <p>What would you like to find in your mail?</p>}
          {pending && <p role="status">Searching your mail…</p>}
          <div ref={bottom} />
        </div>
        {error && <p role="alert">{error}</p>}
        {status && <div className="status">{status} <a href="http://127.0.0.1:8000/auth/google/login"
          target="_blank" rel="noreferrer">Sign in with Google ↗</a></div>}
        <form onSubmit={submit}>
          <input ref={input} aria-label="Ask about your mail" placeholder="Ask about your mail…"
            value={text} readOnly={pending} maxLength={1000} onChange={e => setText(e.target.value)} />
          <button type="submit" disabled={pending || !user || !text.trim()} aria-label="Send question">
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
