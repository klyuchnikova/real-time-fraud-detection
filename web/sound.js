const button = document.getElementById('sound-toggle')
const fade = 1.6
let muted = localStorage.getItem('table.sound.muted') === 'true'
let recording = false
let context, master, current, pending, wanted
let nextKey = 0
const effects = new Map()

function available() {
  return !muted && !recording && !document.hidden
}

function updateVolume() {
  if (!master) return
  const now = context.currentTime
  master.gain.cancelScheduledValues(now)
  if (available()) master.gain.setTargetAtTime(1, now, .06)
  else master.gain.setValueAtTime(0, now)
}

export function setRecording(value) {
  if (recording === value) return
  recording = value
  updateVolume()
}

async function load(file) {
  const response = await fetch('/assets/sound/' + file)
  if (!response.ok) throw Error('Sound unavailable')
  return context.decodeAudioData(await response.arrayBuffer())
}

function fadeOut() {
  if (!current) return
  const {source, gain, start} = current
  const now = context.currentTime
  gain.gain.cancelScheduledValues(now)
  gain.gain.setValueAtTime(Math.min(1, (now - start) / fade), now)
  gain.gain.linearRampToValueAtTime(0, now + fade)
  source.stop(now + fade)
  current = null
}

async function syncRoom() {
  if (!context || !wanted) {
    pending = null
    fadeOut()
    return
  }
  if (current?.name === wanted) {
    pending = null
    return
  }
  if (muted) {
    pending = null
    fadeOut()
    return
  }
  if (pending?.name === wanted) return
  const request = {name:wanted}
  pending = request
  try {
    const buffer = await load(request.name + '.ogg')
    if (pending !== request) return
    const source = context.createBufferSource()
    const gain = context.createGain()
    const start = context.currentTime
    source.buffer = buffer
    source.loop = true
    source.connect(gain).connect(master)
    source.onended = () => { source.disconnect(); gain.disconnect() }
    fadeOut()
    gain.gain.setValueAtTime(0, start)
    gain.gain.linearRampToValueAtTime(1, start + fade)
    source.start(start)
    current = {name:request.name, source, gain, start}
  } catch {
    if (pending === request) fadeOut()
  } finally {
    if (pending === request) pending = null
  }
}

export function setSoundScene(scene, facts = []) {
  const phoneOff = (scene === 'exchange' || scene === 'lobby') && (facts.includes('phone_tip') || facts.includes('silence'))
  const drumOff = scene === 'laundry' && facts.includes('stopped')
  const name = phoneOff || drumOff ? scene + '_quiet' : scene
  if (wanted === name) return
  wanted = name
  syncRoom()
}

function unlock() {
  if (muted || document.hidden) return
  if (!context) {
    const Audio = window.AudioContext || window.webkitAudioContext
    if (!Audio) return
    try {
      context = new Audio()
      master = context.createGain()
      master.gain.value = 0
      master.connect(context.destination)
      updateVolume()
    } catch { return }
    for (const name of ['key', 'injury']) {
      load(name + '.wav').then(buffer => effects.set(name, buffer)).catch(() => {})
    }
  }
  if (context.state !== 'running') context.resume().catch(() => {})
  syncRoom()
}

function play(name, rate) {
  const buffer = effects.get(name)
  if (!buffer || context.state !== 'running' || !available()) return
  const source = context.createBufferSource()
  source.buffer = buffer
  source.playbackRate.value = rate
  source.connect(master)
  source.onended = () => source.disconnect()
  source.start()
}

export function typeKey() {
  const now = performance.now()
  if (now < nextKey) return
  nextKey = now + 62 + Math.random() * 43
  play('key', .89 + Math.random() * .23)
}

export function soundInjury() {
  play('injury', 1)
}

function showPreference() {
  button.setAttribute('aria-pressed', String(!muted))
  button.title = muted ? 'Включить звук' : 'Выключить звук'
}

button.addEventListener('click', () => {
  muted = !muted
  localStorage.setItem('table.sound.muted', String(muted))
  showPreference()
  updateVolume()
  if (!muted) unlock()
})
for (const event of ['click', 'keydown']) {
  document.addEventListener(event, e => {
    if (!e.repeat && !button.contains(e.target)) unlock()
  }, true)
}
document.addEventListener('visibilitychange', () => {
  updateVolume()
  if (!document.hidden && context) unlock()
})
showPreference()
