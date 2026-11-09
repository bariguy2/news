import { useEffect, useRef, useState } from 'react'
import { TEAMS, TOPICS } from '../interests.js'


function Choices({ label, options, selected, onToggle, children }) {
  return <fieldset className="interest-choices">
    <legend>{label}</legend>
    <div className="interest-chips">
      {options.map((option) => <label className={`interest-chip ${selected.includes(option) ? 'selected' : ''}`} key={option}>
        <input type="checkbox" checked={selected.includes(option)} onChange={() => onToggle(option)} />
        <span>{option}</span>
      </label>)}
      {children}
    </div>
  </fieldset>
}


function tagKey(name) {
  return name.normalize('NFKC').toLowerCase().match(/[\p{L}\p{N}]+/gu)?.join(' ') ?? ''
}


const topicIcons = {
  add: 'M12 5v14M5 12h14',
  edit: 'm14 6 4 4M5 19l4-1L20 7l-4-4L5 14l-1 5Z',
  remove: 'm6 6 12 12M18 6 6 18',
}

function TopicIcon({ kind }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
    strokeLinecap="round" strokeLinejoin="round"><path d={topicIcons[kind]} /></svg>
}

function TopicChoices({ category, selected, onChange }) {
  const [editor, setEditor] = useState(null)
  const [error, setError] = useState('')
  const plus = useRef(null)
  const input = useRef(null)
  const restoreFocus = useRef(false)
  const config = TOPICS[category]
  const presets = config?.options ?? []
  const custom = selected.filter((topic) => !presets.includes(topic))

  useEffect(() => {
    if (editor === null && restoreFocus.current) {
      plus.current?.focus()
      restoreFocus.current = false
    }
  }, [editor])

  function hasRoom() {
    if (selected.length >= 20) {
      setError('Choose up to 20 topics per category.')
      return false
    }
    return true
  }

  function togglePreset(topic) {
    const chosen = selected.includes(topic)
    if (!chosen && !hasRoom()) return
    onChange(chosen ? selected.filter((name) => name !== topic) : [...selected, topic])
    setError('')
  }

  function openEditor(original = null) {
    setEditor({ original, value: original ?? '' })
    setError('')
  }

  function closeEditor(focusPlus) {
    restoreFocus.current = focusPlus
    setEditor(null)
    setError('')
  }

  function saveTag(focusPlus) {
    const name = editor.value.trim()
    if (!name && !focusPlus) { closeEditor(false); return }
    const key = tagKey(name)
    if (!key) { setError('Enter a tag with a letter or number.'); return }
    const topic = presets.find((option) => tagKey(option) === key) ?? name
    const duplicate = selected.some((option) => option !== editor.original && tagKey(option) === key)
    if (duplicate) {
      if (editor.original === null) closeEditor(focusPlus)
      else setError('That topic is already selected.')
      return
    }
    if (editor.original === null && !hasRoom()) return
    onChange(editor.original === null
      ? [...selected, topic]
      : selected.map((option) => option === editor.original ? topic : option))
    closeEditor(focusPlus)
  }

  function removeTag() {
    if (editor.original !== null) onChange(selected.filter((topic) => topic !== editor.original))
    closeEditor(true)
  }

  function renderEditor() {
    return <div className="custom-topic" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) saveTag(false)
    }}>
      <input ref={input} autoFocus className="interest-chip custom-topic-input"
        aria-label={editor.original === null ? `Add custom tag for ${category}` : `Edit topic ${editor.original}`}
        placeholder="Add your topic" maxLength={80} value={editor.value}
        onChange={(event) => { setEditor({ ...editor, value: event.target.value }); setError('') }}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing) return
          if (event.key === 'Enter') { event.preventDefault(); saveTag(true) }
          if (event.key === 'Escape') { event.preventDefault(); closeEditor(true) }
        }} />
      <button type="button" className="custom-topic-action is-removing"
        aria-label={editor.original === null ? 'Discard new topic' : `Remove topic ${editor.original}`}
        onMouseDown={(event) => event.preventDefault()} onClick={removeTag}>
        <TopicIcon kind="remove" />
      </button>
    </div>
  }

  return <>
    <Choices label={config?.label ?? 'Topics'} options={presets} selected={selected} onToggle={togglePreset}>
      {custom.map((topic) => <div className="custom-topic-slot" key={topic}>
        {editor?.original === topic ? renderEditor() : <div className="custom-topic">
          <span className="interest-chip selected custom-topic-label">{topic}</span>
          <button type="button" className="custom-topic-action" aria-label={`Edit topic ${topic}`}
            onClick={() => openEditor(topic)}><TopicIcon kind="edit" /></button>
        </div>}
      </div>)}
      {editor?.original === null && renderEditor()}
      <button ref={plus} type="button" className="interest-chip custom-topic-plus"
        aria-label={`Add tag to ${category}`} onClick={() => {
          if (editor) input.current?.focus()
          else if (hasRoom()) openEditor()
        }}><TopicIcon kind="add" /></button>
    </Choices>
    {error && <p className="form-error custom-topic-error" role="alert">{error}</p>}
  </>
}


function TeamChoices({ sport, selected, onToggle }) {
  const [team, setTeam] = useState('')
  const [error, setError] = useState('')
  const options = [...new Set([...(TEAMS[sport] ?? []), ...selected])]
  function toggleTeam(teamName) {
    if (!selected.includes(teamName) && selected.length >= 20) {
      setError('Choose up to 20 teams per sport.')
      return
    }
    onToggle(teamName)
    setError('')
  }
  function addTeam() {
    const name = options.find((item) => item.toLowerCase() === team.trim().toLowerCase()) ?? team.trim()
    if (!name) { setError('Enter a team name.'); return }
    if (selected.length >= 20 && !selected.includes(name)) { setError('Choose up to 20 teams per sport.'); return }
    if (!selected.some((item) => item.toLowerCase() === name.toLowerCase())) onToggle(name)
    setTeam('')
    setError('')
  }
  return <div className="sport-teams">
    <Choices label={`${sport} teams`} options={options} selected={selected} onToggle={toggleTeam} />
    <div className="custom-interest">
      <label htmlFor={`team-${sport.replaceAll(' ', '-')}`}>Add another {sport.toLowerCase()} team</label>
      <div className="custom-interest-controls">
        <input id={`team-${sport.replaceAll(' ', '-')}`} value={team} maxLength={80} placeholder="Team name"
          onChange={(event) => { setTeam(event.target.value); setError('') }}
          onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); addTeam() } }} />
        <button type="button" className="secondary-button" onClick={addTeam}>Add team</button>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  </div>
}


export default function FocusedInterests({ categories, interests, onChange, disabled }) {
  function updateTopics(category, topics) {
    const current = interests[category] ?? { topics: [], teams: {} }
    const teams = Object.fromEntries(Object.entries(current.teams).filter(([sport]) => topics.includes(sport)))
    onChange({ ...interests, [category]: { topics, teams } })
  }
  function toggleTeam(sport, team) {
    const current = interests.Sports
    const selected = current.teams[sport] ?? []
    const teams = { ...current.teams, [sport]: selected.includes(team)
      ? selected.filter((item) => item !== team) : [...selected, team] }
    if (!teams[sport].length) delete teams[sport]
    onChange({ ...interests, Sports: { ...current, teams } })
  }
  return <fieldset className="focused-interests" disabled={disabled}>
    <legend className="sr-only">Focused interests</legend>
    {categories.map((category) => {
      const current = interests[category] ?? { topics: [], teams: {} }
      return <section className="interest-section" key={category} aria-labelledby={`interest-${category}`}>
        <h2 id={`interest-${category}`}>{category}</h2>
        <TopicChoices category={category} selected={current.topics} onChange={(topics) => updateTopics(category, topics)} />
        {category === 'Sports' && current.topics.filter((topic) => TOPICS.Sports.options.includes(topic))
          .map((sport) => <TeamChoices key={sport} sport={sport}
            selected={current.teams[sport] ?? []} onToggle={(team) => toggleTeam(sport, team)} />)}
      </section>
    })}
  </fieldset>
}
