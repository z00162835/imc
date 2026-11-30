import assert from 'node:assert/strict'
import { test } from 'node:test'
import { filterSlashSkills, slashInsert, slashPrefix } from './src/slashSkills.ts'

const skills = [{ id: 'report', description: '生成报告' }]

test('输入斜杠时列出内置技能，选定后留在技能名后面', () => {
  assert.equal(slashPrefix('/'), '')
  assert.deepEqual(filterSlashSkills(skills, '/'), skills)
  assert.deepEqual(filterSlashSkills(skills, '/re'), skills)
  assert.deepEqual(filterSlashSkills(skills, '/REPORT'), skills)
  assert.deepEqual(filterSlashSkills(skills, '/nope'), [])
  assert.equal(slashPrefix('/report Joy'), null)
  assert.deepEqual(filterSlashSkills(skills, '/report Joy'), [])
  assert.equal(slashInsert('report'), '/report ')
})
