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
  id: string
  turns: Turn[]
}

export type User = { id: number; name: string }

export async function currentUser(): Promise<User | null> {
  const response = await fetch('/auth/google/me', { cache: 'no-store' })
  if (response.status === 401 || response.status === 403) return null
  if (!response.ok) throw new Error('Cannot reach the API.')
  return response.json()
}

export async function ask(question: string): Promise<Turn> {
  const response = await fetch('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
  if (!response.ok) throw new Error('Could not get an answer. Please try again.')
  const { answer, sources } = await response.json()
  return { question, answer, sources }
}
