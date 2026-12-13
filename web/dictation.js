import {setRecording} from './sound.js'

const button = document.getElementById('microphone')
const status = document.getElementById('mic-status')
const field = document.getElementById('words')
const form = document.getElementById('move')
const rate = 16000
const pauseSamples = 1.5 * rate
const previewSamples = rate
let active = null

function release(session) {
  clearTimeout(session.timer)
  session.stream?.getTracks().forEach(track => track.stop())
  session.node?.disconnect()
  if (session.context && session.context.state !== 'closed') session.context.close().catch(()=>{})
}

function reset() {
  const session = active
  active = null
  if (session) {
    session.controller.abort()
    release(session)
    setRecording(false)
  }
  field.readOnly = false
  button.textContent = 'Диктовать · Пробел'
  button.setAttribute('aria-pressed', 'false')
  status.textContent = ''
}

export function cancelDictation() {
  if (active) {
    field.value = active.draft
    field.setSelectionRange(active.start, active.end)
  }
  reset()
}

async function recognize(session) {
  let audio = new Blob(session.chunks, {type:'application/octet-stream'})
  if (session.voiced >= rate * .12) {
    const start = Math.max(0, session.firstVoice - rate * .6)
    const end = Math.min(session.samples, session.lastVoice + rate)
    audio = audio.slice(start * 2, end * 2, audio.type)
  }
  const response = await fetch('/speech/transcribe', {
    method:'POST', body:audio,
    signal:session.controller.signal
  })
  if (!response.ok) throw Error(response.status === 401 ? 'Войдите снова для диктовки.' : 'Распознаватель недоступен.')
  return (await response.json()).text.trim()
}

function showTranscript(session, text) {
  const before = session.draft.slice(0, session.start)
  const after = session.draft.slice(session.end)
  const prefix = before && !/\s$/.test(before) ? before+' ' : before
  const suffix = after && !/^\s/.test(after) ? ' '+after : after
  const value = prefix + text + suffix
  if (value.length > field.maxLength) throw Error('Для расшифровки не хватает места в реплике.')
  field.value = value
  field.setSelectionRange(prefix.length+text.length, prefix.length+text.length)
}

async function preview(session) {
  try {
    const text = await recognize(session)
    if (active === session && session.phase === 'recording' && text) showTranscript(session, text)
  } catch {
    if (active === session && session.phase === 'recording') status.textContent = 'Запись продолжается. Уточню текст в конце фразы.'
  } finally {
    session.preview = null
  }
}

async function finish(session) {
  session.phase = 'transcribing'
  release(session)
  setRecording(false)
  button.setAttribute('aria-pressed', 'false')
  button.textContent = 'Отменить диктовку'
  status.textContent = 'Распознаю конец фразы…'
  try {
    if (session.samples < 1600) throw Error('Запись слишком короткая.')
    await session.preview
    if (active !== session) return
    const text = await recognize(session)
    if (active !== session) return
    if (!text) throw Error('Речь не распознана.')
    showTranscript(session, text)
    reset()
    field.focus({preventScroll:true})
    form.requestSubmit()
  } catch (err) {
    if (active === session) {
      cancelDictation()
      status.textContent = err.message
    }
  }
}

export function finishDictation() {
  if (!active) return false
  if (active.phase === 'recording') finish(active)
  return true
}

function recordChunk(session, data) {
  if (active !== session || session.phase !== 'recording') return
  const part = data.subarray(0, 20*rate - session.samples)
  session.chunks.push(part)
  session.samples += part.length
  let energy = 0
  for (const sample of part) energy += sample * sample
  if (energy > part.length * 260 ** 2) {
    if (!session.voiced) session.firstVoice = session.samples - part.length
    session.voiced += part.length
    session.lastVoice = session.samples
  }
  const heardSpeech = session.voiced >= rate * .12
  if (session.samples >= 20*rate || (heardSpeech && session.samples - session.lastVoice >= pauseSamples)) {
    finish(session)
  } else if (heardSpeech && !session.preview && session.samples - session.lastPreview >= previewSamples) {
    session.lastPreview = session.samples
    session.preview = preview(session)
  }
}

async function toggle() {
  if (button.disabled || form.inert) return
  if (active) {
    if (active.phase === 'recording') finishDictation()
    else cancelDictation()
    return
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    status.textContent = 'Микрофон доступен на localhost или через HTTPS.'
    return
  }
  const session = {
    phase:'starting', chunks:[], samples:0, lastVoice:0, voiced:0, lastPreview:0,
    draft:field.value, start:field.selectionStart, end:field.selectionEnd, controller:new AbortController()
  }
  active = session
  setRecording(true)
  field.readOnly = true
  status.textContent = 'Подключаю микрофон…'
  try {
    session.context = new AudioContext({sampleRate:rate})
    await session.context.resume()
    if (session !== active) return
    session.stream = await navigator.mediaDevices.getUserMedia({audio:{
      channelCount: {ideal:1}, echoCancellation: {ideal:true},
      noiseSuppression: {ideal:true}, autoGainControl: {ideal:true}
    }})
    if (session !== active) { release(session); return }
    await session.context.audioWorklet.addModule('/assets/pcm-worklet.js')
    if (session !== active) return
    session.node = new AudioWorkletNode(session.context, 'pcm-recorder', {numberOfOutputs:0})
    const highpass = session.context.createBiquadFilter()
    highpass.type = 'highpass'
    highpass.frequency.value = 45
    highpass.Q.value = -3
    session.context.createMediaStreamSource(session.stream).connect(highpass).connect(session.node)
    session.phase = 'recording'
    session.node.port.onmessage = ({data}) => recordChunk(session, data)
    session.stream.getAudioTracks()[0].onended = () => {
      if (session === active && session.phase === 'recording') finish(session)
    }
    session.timer = setTimeout(() => {
      if (session === active && session.phase === 'recording') finish(session)
    }, 20000)
    button.textContent = 'Завершить и отправить'
    button.setAttribute('aria-pressed', 'true')
    status.textContent = 'Говорите. Пауза отправит фразу мастеру. Esc — отмена.'
  } catch (err) {
    if (active === session) {
      cancelDictation()
      status.textContent = err.name === 'NotAllowedError' ? 'Разрешите доступ к микрофону в браузере.' : 'Не удалось включить микрофон.'
    }
  }
}

button.addEventListener('click', toggle)
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && active) {
    event.preventDefault()
    cancelDictation()
    return
  }
  if (event.code !== 'Space' || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
      document.getElementById('table').hidden || form.hidden || form.inert) return
  const emptyDraft = event.target === field && !field.value
  if (!active && !emptyDraft && (event.target.isContentEditable || event.target.closest('input,textarea,select,button,a,summary'))) return
  if (event.target === button) return
  event.preventDefault()
  if (!event.repeat) toggle()
})
document.addEventListener('visibilitychange', () => { if (document.hidden) cancelDictation() })
window.addEventListener('pagehide', cancelDictation)
