import assert from 'node:assert/strict'
import test from 'node:test'
import { describeSync, gmailAccounts, syncActive, updateSync } from '../src/gmail.ts'

test('missing history never implies a successful sync', () => {
  assert.equal(describeSync({ sync_status: null, auto_sync: false }), 'Auto-sync off')
  assert.equal(describeSync({ sync_status: null, auto_sync: true }), 'Auto-sync on')
  assert.equal(describeSync({ sync_status: 'unavailable' }), 'Sync status unavailable')
})

test('active, partial and completed jobs have distinct labels', () => {
  assert.equal(describeSync({ sync_status: 'running' }), 'Syncing…')
  assert.equal(describeSync({ sync_status: 'partial' }), 'Some emails failed to sync')
  assert.equal(describeSync({ sync_status: 'completed' }), 'Sync completed')
})

test('account status only reads and never triggers a sync', async t => {
  const signal = new AbortController().signal
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/gmail/accounts')
    assert.deepEqual(options, { cache: 'no-store', signal })
    return Response.json([])
  })
  assert.deepEqual(await gmailAccounts(signal), [])
})

test('unavailable accounts are not treated as disconnected', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 503 }))
  await assert.rejects(gmailAccounts(new AbortController().signal), /Could not load/)
})

const account = { account_id: 7, auto_sync: false, sync_status: null }

test('manual sync targets the chosen account and marks it busy', async t => {
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/gmail/jobs?account_id=7')
    assert.equal(options.method, 'POST')
    return Response.json({ account_id: 7, status: 'queued' }, { status: 202 })
  })
  const queued = await updateSync(account, 'manual')
  assert.equal(syncActive(queued), true)
  assert.equal(syncActive({ ...queued, sync_status: 'running' }), true)
  assert.equal(syncActive({ ...queued, sync_status: 'completed' }), false)
  assert.equal(queued.auto_sync, false)
})

test('switch sends explicit on and off settings', async t => {
  const sent = []
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/gmail/accounts/7/schedule')
    assert.equal(options.method, 'PUT')
    const { enabled } = JSON.parse(options.body)
    sent.push(enabled)
    return Response.json({ account_id: 7, enabled })
  })
  const on = await updateSync(account, 'schedule')
  assert.equal(on.auto_sync, true)
  assert.equal((await updateSync(on, 'schedule')).auto_sync, false)
  assert.deepEqual(sent, [true, false])
})

test('failed requests leave the original settings intact', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 401 }))
  await assert.rejects(updateSync(account, 'schedule'), /sign in/)
  await assert.rejects(updateSync(account, 'manual'), /sign in/)
  assert.equal(account.auto_sync, false)
  assert.equal(account.sync_status, null)
})
