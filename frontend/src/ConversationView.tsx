import type { Conversation, Source } from './chat'
import './citation.css'

function Citation({ source }: { source: Source }) {
  const { subject, filename, page, quote } = source
  const inSubject = !filename && quote && subject.includes(quote)

  return (
    <details className="citation">
      <summary>
        <span className="stamp" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none"
            stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round">
            {filename ? <path d="M6 2h8l5 5v15H6z M14 2v6h5 M9 13h7 M9 17h5" /> : <>
              <rect x="2" y="5" width="20" height="14" rx="2" />
              <path d="m3 6 9 7 9-7" />
            </>}
          </svg>
        </span>
        <span className="citation-copy">
          <span className="citation-label">
            {filename ? 'PDF attachment' : 'From your inbox'}
            {filename && page != null && ' · Page ' + page}
          </span>
          <span className="citation-title">{filename || subject || 'No subject'}</span>
        </span>
        <svg className="chevron" aria-hidden="true" viewBox="0 0 16 16" width="16" height="16">
          <path d="m3 6 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.6" />
        </svg>
      </summary>
      <div className={inSubject ? 'excerpt subject-quote' : 'excerpt'}>
        {filename && subject && <small>{subject}</small>}
        <blockquote>{inSubject ? subject : quote}</blockquote>
      </div>
    </details>
  )
}

export default function ConversationView({ chat }: { chat: Conversation }) {
  return chat.turns.map(({ question, answer, sources }, index) => (
    <section className="turn" key={chat.id + '-' + index}>
      <p className="question">{question}</p>
      <p className="answer">{answer}</p>
      {sources.map((source, position) => (
        <Citation key={position} source={source} />
      ))}
    </section>
  ))
}
