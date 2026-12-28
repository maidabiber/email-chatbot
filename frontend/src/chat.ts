export type Source = {
  email_id: number
  subject: string
  filename: string | null
  page: number | null
  quote: string
}

export type Turn = {
  question: string
  answer: string
  sources: Source[]
}

export type Conversation = {
  id: number
  turns: Turn[]
}

export type User = { id: number; name: string }

export async function currentUser(): Promise<User | null> {
  const response = await fetch('/auth/google/me', { cache: 'no-store' })
  if (response.status === 401 || response.status === 403) return null
  if (!response.ok) throw new Error('Cannot reach the API.')
  return response.json()
}

export type Summary = { id: number; title: string }
type Message = { role: 'user' | 'assistant'; content: string; sources: Source[] }

export async function listChats(offset: number, signal: AbortSignal): Promise<Summary[]> {
  const response = await fetch('/conversations?limit=21&offset=' + offset, {
    cache: 'no-store', signal,
  })
  if (!response.ok) throw new Error('Could not load conversations.')
  return response.json()
}

export async function openChat(id: number): Promise<Conversation> {
  const response = await fetch('/conversations/' + id, { cache: 'no-store' })
  if (!response.ok) throw new Error('Could not open conversation.')
  const { messages }: { messages: Message[] } = await response.json()
  const turns: Turn[] = []
  for (let i = 0; i < messages.length; i += 2) {
    const question = messages[i]
    const reply = messages[i + 1]
    if (question.role !== 'user' || reply?.role !== 'assistant') {
      throw new Error('Incomplete conversation.')
    }
    turns.push({ question: question.content, answer: reply.content, sources: reply.sources })
  }
  return { id, turns }
}

export async function ask(
  question: string,
  conversationId?: number,
): Promise<{ conversationId: number; turn: Turn }> {
  const response = await fetch('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, conversation_id: conversationId }),
  })
  if (!response.ok) {
    const messages: Record<number, string> = {
      401: 'Your session has expired. Please sign in again.',
      404: 'This conversation is no longer available.',
      429: 'Too many requests. Please wait a moment and try again.',
      502: 'The AI returned an invalid response. Please try again.',
      503: 'A service is temporarily unavailable. Please try again later.',
      504: 'The AI took too long to respond. Please try again.',
    }
    throw new Error(messages[response.status] ?? 'Could not get an answer. Please try again.')
  }
  const { conversation_id, answer, sources } = await response.json()
  return { conversationId: conversation_id, turn: { question, answer, sources } }
}
