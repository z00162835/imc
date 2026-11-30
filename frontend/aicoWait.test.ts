import assert from 'node:assert/strict'
import test from 'node:test'
import { waitSeconds } from './src/aicoWait.ts'

test('不足一秒记 0，满秒向下取整', () => {
  assert.equal(waitSeconds(0), 0)
  assert.equal(waitSeconds(999), 0)
  assert.equal(waitSeconds(1000), 1)
  assert.equal(waitSeconds(1900), 1)
  assert.equal(waitSeconds(-20), 0)
})
