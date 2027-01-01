import { expect, it } from 'vitest'
import { directCommand, resolveSelection } from './assistantActions.js'

const first = { id: 7, url: 'https://example.org/a' }
const second = { id: 8, url: 'https://example.org/b' }
const feed = [second, first]
const results = { articles: [first, second] }

it('only recognizes whole, explicit single-article requests for direct execution', () => {
  expect(directCommand('Please save the second one.')).toEqual({
    kind: 'action', operation: 'save', positions: [2], target: 'results',
  })
  expect(directCommand('Summarize it').target).toBe('last')
  expect(directCommand('Remove #2').operation).toBe('remove')
  for (const text of ['Do not save 1', 'Save the first two', 'Save 1 and 2', 'Can I save 1?', '“Save it”']) {
    expect(directCommand(text)).toBeNull()
  }
})

it('preserves numbered search order and refuses ambiguous or missing selections', () => {
  const action = directCommand('save 2')
  expect(resolveSelection(action, [results], feed, [])).toEqual([second])
  expect(resolveSelection(action, [results, { articles: [] }], feed, [])).toEqual([])
  expect(resolveSelection(directCommand('save it'), [results], feed, [])).toEqual([])
  const focus = { position: 2, articles: [second] }
  expect(resolveSelection(directCommand('save it'), [results, focus], feed, [])).toEqual([second])
  expect(resolveSelection({ ...action, positions: [1, 3] }, [results], feed, [])).toEqual([])
})
