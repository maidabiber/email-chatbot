import { useRef, useState, type FormEvent } from 'react'
import { deleteChat, renameChat, type Summary } from './chat'

type Props = {
  item: Summary
  selected: boolean
  busy: boolean
  onOpen: () => void
  onDelete: (id: number) => void
  onRename: (updated: Summary) => void
}

export default function ConversationRow({ item, selected, busy, onOpen, onRename, onDelete }: Props) {
  const actions = useRef<HTMLDivElement>(null)
  const actionsId = 'chat-actions-' + item.id
  const [title, setTitle] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const confirmation = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const field = useRef<HTMLInputElement>(null)
  const length = Array.from(title.trim()).length

  function confirmDelete() {
    actions.current?.hidePopover()
    setError('')
    trigger.current?.focus()
    confirmation.current?.showModal()
  }

  async function remove() {
    if (saving) return
    setSaving(true)
    setError('')
    try {
      await deleteChat(item.id)
      if (!confirmation.current) return
      confirmation.current.close()
      onDelete(item.id)
    } catch (err) {
      setError(err instanceof Error && err.name === 'Error'
        ? err.message : 'Could not delete the conversation. Please try again.')
    } finally {
      setSaving(false)
    }
  }

  function editTitle() {
    actions.current?.hidePopover()
    setError('')
    setTitle(item.title)
    trigger.current?.focus()
    dialog.current?.showModal()
    requestAnimationFrame(() => field.current?.select())
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (saving || !length || length > 200) return
    setSaving(true)
    setError('')
    try {
      const updated = await renameChat(item.id, title.trim())
      if (!dialog.current) return
      onRename(updated)
      dialog.current.close()
    } catch (err) {
      setError(err instanceof Error && err.name === 'Error'
        ? err.message : 'Could not save the title. Please try again.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="chat-row">
      <button aria-current={selected} disabled={busy} title={item.title}
        onClick={onOpen}>{item.title}</button>
      <button className="actions" ref={trigger} aria-label={'Actions for ' + item.title}
        popoverTarget={actionsId} disabled={busy}>
        <span aria-hidden="true">&#8943;</span>
      </button>
      <div className="chat-actions" id={actionsId} ref={actions} popover="auto"
        onBeforeToggle={event => {
          if (event.newState !== 'open' || !trigger.current) return
          const rect = trigger.current.getBoundingClientRect()
          const style = event.currentTarget.style
          style.right = window.innerWidth - rect.right + 'px'
          const above = window.innerHeight - rect.bottom < 110
          style.top = above ? 'auto' : rect.bottom + 4 + 'px'
          style.bottom = above ? window.innerHeight - rect.top + 4 + 'px' : 'auto'
        }}>
        <button disabled={busy} onClick={editTitle}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"
            stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
            <path d="m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1 1-5ZM14 6l4 4" />
          </svg>
          Rename
        </button>
        <button className="delete-action" disabled={busy} onClick={confirmDelete}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"
            stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
            <path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7" />
          </svg>
          Delete
        </button>
      </div>
      <dialog ref={confirmation} className="delete-dialog" aria-label="Delete conversation?"
        aria-describedby={'delete-info-' + item.id} onCancel={e => { if (saving) e.preventDefault() }}>
        <h2>Delete conversation?</h2>
        <div id={'delete-info-' + item.id}>
          <p>&ldquo;{item.title}&rdquo;</p>
          This removes the conversation from your history. Its messages and sources stay in the database.
        </div>
        {error && <div role="alert">{error}</div>}
        <div className="rename-buttons">
          <button type="button" disabled={saving} onClick={() => confirmation.current?.close()}>Cancel</button>
          <button className="delete-confirm" disabled={saving} onClick={remove}>
            {saving ? 'Deleting...' : 'Delete'}
          </button>
        </div>
      </dialog>
      <dialog ref={dialog} aria-label="Rename conversation"
        onCancel={event => { if (saving) event.preventDefault() }}>
        <form className="rename-form" onSubmit={save}>
          <label>Rename conversation
            <input ref={field} value={title} readOnly={saving} required
              onChange={e => { setTitle(e.target.value); setError('') }} />
          </label>
          {length > 200 && <div role="alert">Use up to 200 characters.</div>}
          {error && <div role="alert">{error}</div>}
          <div className="rename-buttons">
            <button type="button" disabled={saving} onClick={() => dialog.current?.close()}>Cancel</button>
            <button type="submit" disabled={saving || !length || length > 200 || title.trim() === item.title}>
              {saving ? 'Saving...' : 'Save'}
            </button>
          </div>
        </form>
      </dialog>
    </div>
  )
}
