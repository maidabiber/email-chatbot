import type { Conversation } from './chat'

export default function ConversationView({ chat }: { chat?: Conversation }) {
  return chat?.turns.map(({ question, answer, sources }, index) => (
    <section className="turn" key={index}>
      <p className="question">{question}</p>
      <p className="answer">{answer}</p>
      {sources.map(source => (
        <article key={source.email_id}>
          <small>{chat.id === 'example' ? 'From Lejla · Tuesday · Example' : 'Source'}</small>
          <h2>{source.subject || 'No subject'}</h2>
          {source.filename && <small>{source.filename} · Page {source.page}</small>}
          <blockquote>“{source.quote}”</blockquote>
        </article>
      ))}
    </section>
  ))
}
