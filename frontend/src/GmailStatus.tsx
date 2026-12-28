import { useEffect, useState } from 'react'
import { currentUser } from './chat'
import { describeSync, gmailAccounts, syncActive, updateSync, type GmailAccount } from './gmail'
import './gmail.css'

export default function GmailStatus({ userId }: { userId: number }) {
  const [accounts, setAccounts] = useState<GmailAccount[] | null>(null)
  const [failed, setFailed] = useState(false)

  const [pending, setPending] = useState<{ id: number; action: 'manual' | 'schedule' } | null>(null)
  const [error, setError] = useState<{ id: number; message: string } | null>(null)

  async function change(account: GmailAccount, action: 'manual' | 'schedule') {
    if (pending || (action === 'manual' && syncActive(account))) return
    const id = account.account_id
    setPending({ id, action })
    setError(null)
    try {
      const updated = await updateSync(account, action)
      setAccounts(rows => rows?.map(row => row.account_id === id ? updated : row) ?? null)
    } catch (err) {
      const message = err instanceof Error && err.name === 'Error'
        ? err.message : 'Could not reach the server.'
      setError({ id, message })
    } finally {
      setPending(null)
    }
  }

  useEffect(() => {
    if (pending) return
    let request: AbortController | undefined
    let timer: number
    async function refresh() {
      window.clearTimeout(timer)
      request?.abort()
      if (document.hidden) return
      request = new AbortController()
      const { signal } = request
      let delay = 60000
      try {
        const rows = await gmailAccounts(signal)
        if (signal.aborted) return
        const user = await currentUser()
        if (signal.aborted) return
        if (user?.id !== userId) {
          setAccounts(null)
          setFailed(true)
          return
        }
        setAccounts(rows)
        setFailed(false)
        if (rows.some(syncActive)) {
          delay = 5000
        }
      } catch {
        if (signal.aborted) return
        setAccounts(null)
        setFailed(true)
      }
      timer = window.setTimeout(refresh, delay)
    }
    void refresh()
    document.addEventListener('visibilitychange', refresh)
    return () => {
      request?.abort()
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [userId, pending])

  return (
    <section className="gmail-status" aria-label="Gmail accounts">
      {failed && <small>Gmail status unavailable</small>}
      {!failed && !accounts && <small>Checking Gmail…</small>}
      {accounts?.length === 0 && <small>No Gmail account connected</small>}
      {accounts?.map(account => (
        <div className="gmail-address" key={account.account_id}>
          <div className="gmail-title">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
              strokeWidth="1.65" strokeLinejoin="round" aria-hidden="true">
              <rect x="2" y="4" width="20" height="16" rx="3" />
              <path d="m3 6 9 7 9-7" />
            </svg>
            Gmail
            <button type="button" className="sync-toggle" title="Sync settings"
              popoverTarget={'sync-controls-' + account.account_id}
              onClick={event => {
                const trigger = event.currentTarget
                const panel = trigger.popoverTargetElement
                if (!(panel instanceof HTMLElement)) return
                const rect = trigger.getBoundingClientRect()
                panel.style.right = Math.max(12, Math.min(window.innerWidth - rect.right,
                  window.innerWidth - 192)) + 'px'
                panel.style.bottom = window.innerHeight - rect.top + 8 + 'px'
                panel.style.maxHeight = Math.max(60, rect.top - 20) + 'px'
              }}>
              <small role="status" data-status={account.sync_status}>
                {account.sync_status === 'completed' ? <>
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path d="m3 8 3 3 7-7" stroke="currentColor" strokeWidth="1.8"
                      strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                  Synced
                </> : account.sync_status ? describeSync(account) : 'Sync settings'}
              </small>
              <svg className="sync-arrow" width="15" height="15" viewBox="0 0 16 16"
                fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                <path d="m4 6 4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </div>
          <span className="gmail-email" title={account.email_address}>{account.email_address}</span>
          <div className="sync-controls" id={'sync-controls-' + account.account_id}
            popover="auto" role="group" aria-label={'Sync settings for ' + account.email_address}>
            <button className="sync-now" type="button" disabled={!!pending || syncActive(account)}
              aria-label={'Sync now for ' + account.email_address}
              onClick={() => change(account, 'manual')}>
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M20 10a8 8 0 0 0-14-4L3 9m0-6v6h6M4 14a8 8 0 0 0 14 4l3-3m0 6v-6h-6" />
              </svg>
              {pending?.id === account.account_id && pending.action === 'manual' ? 'Starting…' : 'Sync now'}
            </button>
            <div className="sync-modes" role="group" aria-label="Sync mode">
              {(['Manual', 'Auto'] as const).map(mode => {
                const selected = account.auto_sync === (mode === 'Auto')
                return (
                  <button key={mode} type="button" aria-pressed={selected} disabled={!!pending}
                    onClick={() => { if (!selected) void change(account, 'schedule') }}>
                    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      {selected && <path d="m3 8 3 3 7-7" stroke="currentColor" strokeWidth="1.8"
                        strokeLinecap="round" strokeLinejoin="round" />}
                    </svg>
                    {mode}
                    {mode === 'Auto' && <span>15 min</span>}
                  </button>
                )
              })}
            </div>
            {pending?.id === account.account_id && pending.action === 'schedule' &&
              <small role="status">Saving...</small>}
            {error?.id === account.account_id && <small role="alert">{error.message}</small>}
          </div>
        </div>
      ))}
    </section>
  )
}
