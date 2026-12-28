const labels = {
  queued: 'Sync queued',
  running: 'Syncing…',
  completed: 'Sync completed',
  partial: 'Some emails failed to sync',
  failed: 'Sync failed',
  cancelled: 'Sync cancelled',
  unavailable: 'Sync status unavailable',
}

export type GmailAccount = {
  account_id: number
  email_address: string
  auto_sync: boolean
  sync_status: keyof typeof labels | null
}

export function describeSync(account: GmailAccount): string {
  if (account.sync_status) return labels[account.sync_status]
  return account.auto_sync ? 'Auto-sync on' : 'Auto-sync off'
}

export async function gmailAccounts(signal: AbortSignal): Promise<GmailAccount[]> {
  const response = await fetch('/gmail/accounts', { cache: 'no-store', signal })
  if (!response.ok) throw new Error('Could not load Gmail accounts.')
  return response.json()
}

export function syncActive(account: GmailAccount) {
  return account.sync_status === 'running' || account.sync_status === 'queued'
}

export async function updateSync(account: GmailAccount, action: 'manual' | 'schedule') {
  const id = account.account_id
  const response = action === 'manual'
    ? await fetch('/gmail/jobs?account_id=' + id, { method: 'POST' })
    : await fetch('/gmail/accounts/' + id + '/schedule', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !account.auto_sync }),
      })
  if (response.status === 401) throw new Error('Please sign in again.')
  if (response.status === 404) throw new Error('Gmail account unavailable.')
  if (!response.ok) throw new Error(action === 'manual'
    ? 'Could not start sync. Try again.' : 'Could not change auto-sync. Try again.')
  const saved = await response.json()
  if (saved.account_id !== id) throw new Error('Could not confirm the update.')
  return action === 'manual'
    ? { ...account, sync_status: saved.status }
    : { ...account, auto_sync: saved.enabled }
}
