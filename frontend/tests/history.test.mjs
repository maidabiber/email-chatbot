import assert from 'node:assert/strict'
import test from 'node:test'
import { groupHistory } from '../src/history.ts'

function chat(id, localDate) {
  return { id, title: 'Chat ' + id, updated_at: localDate.toISOString() }
}

test('groups at local midnight across month and year boundaries', () => {
  const now = new Date(2027, 0, 1, 12)
  const rows = [
    chat(1, new Date(2027, 0, 1)),
    chat(2, new Date(2026, 11, 31, 23, 59)),
    chat(3, new Date(2026, 11, 31)),
    chat(4, new Date(2026, 11, 30)),
    chat(5, new Date(2026, 11, 25)),
    chat(6, new Date(2026, 11, 24, 23, 59)),
  ]
  assert.deepEqual(groupHistory(rows, now).map(([key, items]) => [key, items.map(i => i.id)]),
    [['Today', [1]], ['Yesterday', [2, 3]], ['Previous 7 Days', [4, 5]], ['Older', [6]]])
})

test('skips empty sections and moves conversations after midnight', () => {
  const now = new Date(2026, 9, 25, 23, 59)
  const rows = [chat(1, new Date(2026, 9, 25))]
  assert.deepEqual(groupHistory([], now), [])
  assert.deepEqual(groupHistory(rows, now), [['Today', rows]])
  assert.deepEqual(groupHistory(rows, new Date(2026, 9, 26)), [['Yesterday', rows]])
})

test('uses local days during the spring clock change', () => {
  const now = new Date(2026, 2, 30)
  const rows = [chat(1, new Date(2026, 2, 28, 23, 59))]
  assert.deepEqual(groupHistory(rows, now), [['Previous 7 Days', rows]])
})
