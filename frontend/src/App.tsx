import { useEffect, useRef, useState, type FormEvent } from 'react'
import ConversationView from './ConversationView'
import { ask, currentUser, type Conversation, type User } from './chat'

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [status, setStatus] = useState('Checking your session…')
  const [chats, setChats] = useState<Conversation[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [menu, setMenu] = useState(false)
  const [text, setText] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const [needsLogin, setNeedsLogin] = useState(false)
  const previousUser = useRef<number | undefined>(undefined)
  const chat = chats.find(item => item.id === selected)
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
    setSelected(null)
    setMenu(false)
    if (previousUser.current !== undefined) setText('')
    previousUser.current = user?.id
    setNeedsLogin(false)
    setError('')
  }, [user?.id])

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [chat, pending])

  function select(id: string | null) {
    setSelected(id)
    setNeedsLogin(false)
    setMenu(false)
    setError('')
    setText('')
    input.current?.focus()
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const question = text.trim()
    if (!question || pending) return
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
      const result = await ask(question)
      const account = await currentUser()
      if (account?.id !== user.id) {
        setUser(account)
        setStatus('')
        return
      }
      const next = {
        id: chat?.id ?? crypto.randomUUID(),
        turns: [...(chat?.turns ?? []), result],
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
        <button className="new" disabled={pending} onClick={() => select(null)}>
          <span aria-hidden="true">+</span> New conversation
        </button>
        <nav aria-label="Conversations">
          {chats.length > 0 && <small>This session</small>}
          {chats.map(item => (
            <button key={item.id} aria-current={selected === item.id} disabled={pending}
              onClick={() => select(item.id)}>{item.turns[0].question}</button>
          ))}
        </nav>
        {user ? <div className="profile">
          <span>{user.name.split(/\s+/).map(word => word[0]).slice(0, 2).join('')}</span>
          {user.name}
        </div> : <div className="account">{login}</div>}
      </aside>
      <main>
        <header>
          <span>{chat?.turns[0].question ?? 'New chat'}</span>
        </header>
        <div className="messages" role="log" aria-label="Chat messages">
          {!chat && !pending && user && <h1>{greeting}, {user.name.split(' ')[0]}.</h1>}
          {!user && !status && !needsLogin && (
            <div className="intro">
              <p className="answer">Sign in to search your emails and PDFs.</p>
              <div className="mobile-login">{login}</div>
            </div>
          )}
          {chat && <ConversationView chat={chat} />}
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
            value={pending ? '' : text} readOnly={pending} maxLength={1000}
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
          <button type="submit" disabled={pending || !text.trim()} aria-label="Send question">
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
