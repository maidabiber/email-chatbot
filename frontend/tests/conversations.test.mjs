import assert from 'node:assert/strict'
import test from 'node:test'
import { deleteChat, openChat, renameChat } from '../src/chat.ts'

test('delete accepts an empty response for the selected conversation', async t => {
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/conversations/7')
    assert.equal(options.method, 'DELETE')
    return new Response(null, { status: 204 })
  })
  await deleteChat(7)
})

test('failed deletes are reported to the confirmation dialog', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 404 }))
  await assert.rejects(deleteChat(7), /no longer available/)
})

test('rename sends only the title and uses the saved summary', async t => {
  const saved = { id: 7, title: 'Workshop' }
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/conversations/7')
    assert.equal(options.method, 'PATCH')
    assert.deepEqual(JSON.parse(options.body), { title: 'Workshop' })
    return Response.json(saved)
  })
  assert.deepEqual(await renameChat(7, 'Workshop'), saved)
})

test('reopening uses the saved title and keeps the original question', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    title: 'Workshop',
    updated_at: '2026-12-28T15:00:00Z',
    messages: [
      { role: 'user', content: 'When?' },
      { role: 'assistant', content: 'Monday', sources: [] },
    ],
  }))
  const chat = await openChat(7)
  assert.equal(chat.title, 'Workshop')
  assert.equal(chat.updated_at, '2026-12-28T15:00:00Z')
  assert.equal(chat.turns[0].question, 'When?')
})

test('rename reports an expired session', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 401 }))
  await assert.rejects(renameChat(7, 'Workshop'), /sign in again/i)
})
