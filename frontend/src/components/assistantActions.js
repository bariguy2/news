const ordinals = ['first', 'second', 'third', 'fourth', 'fifth']

// Only an entire, explicit command can skip review. Model proposals never do.
export function directCommand(text) {
  if (/^(?:show |list )?(?:my )?(?:saved articles|bookmarks)[.!]?$/i.test(text)) return { kind: 'saved' }
  const match = /^(?:please )?(save|bookmark|summarize|summarise|remove|unsave) (?:the )?(?:(?:article|story|result) )?(it|this|that|first|second|third|fourth|fifth|#?[1-9]\d{0,2})(?: (?:one|story|article|result))?[.!]?$/i.exec(text)
  if (!match) return null
  const verb = match[1].toLowerCase()
  const operation = verb.startsWith('summar') ? 'summarize' : ['remove', 'unsave'].includes(verb) ? 'remove' : 'save'
  const word = match[2].toLowerCase()
  const position = ordinals.indexOf(word) + 1 || Number(word.replace('#', ''))
  return { kind: 'action', operation, target: position ? 'results' : 'last', positions: [position || 1] }
}

export function resolveSelection(action, turns, feed, saved) {
  const previous = turns.findLast(turn => turn.articles && !turn.position)
  const last = turns.findLast(turn => turn.articles)
  const lists = {
    results: previous?.articles ?? feed,
    feed,
    saved: previous?.savedList ? previous.articles : saved,
    last: last?.articles ?? feed,
  }
  const list = lists[action.target]
  if (!list || (action.target === 'last' && list.length !== 1)) return []
  const selected = action.positions.map(position => list[position - 1])
  if (selected.some(item => !item)) return []
  // A retained bookmark may outlive its feed article. Never guess a summary ID.
  return selected.map(item => item.id ? item : feed.find(card => card.url === item.url) ?? item)
}
