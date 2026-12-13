import {soundInjury, typeKey} from './sound.js'
import {cancelDictation} from './dictation.js'

const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
const continueButton = document.getElementById('scene-continue')
const sceneControls = ['move', 'exits', 'start'].map(id => document.getElementById(id))
let queue = Promise.resolve()
let generation = 0
let advance = null
let readingEnterHeld = false

function setAdvance(label, action) {
  advance = action
  continueButton.hidden = !action
  if (action) continueButton.textContent = label + ' · Enter'
}

function setReadingScene(active) {
  for (const control of sceneControls) control.inert = active
  if (active) cancelDictation()
}

continueButton.addEventListener('click', () => advance?.())
document.addEventListener('keydown', event => {
  if (event.key !== 'Enter' || event.isComposing || event.keyCode === 229 ||
      event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return
  if (!(readingEnterHeld && event.repeat) && (!advance || document.getElementById('words').readOnly)) return
  event.preventDefault()
  event.stopImmediatePropagation()
  if (!event.repeat) {
    readingEnterHeld = true
    advance()
  }
}, true)
document.addEventListener('keyup', event => {
  if (event.key === 'Enter') readingEnterHeld = false
}, true)

export function resetReveal() {
  generation++
  queue = Promise.resolve()
  advance?.()
  setAdvance(null, null)
  setReadingScene(false)
  document.body.classList.remove('reading')
  document.querySelectorAll('.reading-event').forEach(row=>row.classList.remove('reading-event'))
}

function untilSkipped(signal, start) {
  if (signal.aborted) return
  return new Promise(resolve => {
    function finish() {
      signal.removeEventListener('abort', finish)
      cancel()
      resolve()
    }
    const cancel = start(finish)
    signal.addEventListener('abort', finish, {once:true})
  })
}

function pause(ms, signal) {
  return untilSkipped(signal, done => {
    const timer = setTimeout(done, ms)
    return () => clearTimeout(timer)
  })
}

function keepReadingPlace(row) {
  const journal = row.closest('#journal')
  let anchor, offset, width, height
  function remember() {
    const bounds = journal.getBoundingClientRect()
    const top = Math.max(0, bounds.top)
    const bottom = Math.min(innerHeight, bounds.bottom)
    const part = [...row.querySelectorAll('p,h3')].find(element => {
      const rect = element.getBoundingClientRect()
      return element.firstChild?.nodeType === Node.TEXT_NODE && element.firstChild.length && rect.bottom > top && rect.top < bottom
    })
    anchor = null
    if (!part) return
    const text = part.firstChild
    const range = document.createRange()
    let low = 0, high = text.length - 1
    while (low < high) {
      const mid = Math.floor((low + high) / 2)
      range.setStart(text, mid)
      range.setEnd(text, mid + 1)
      if (range.getBoundingClientRect().bottom <= top) low = mid + 1
      else high = mid
    }
    range.setStart(text, low)
    range.setEnd(text, low + 1)
    anchor = range
    offset = range.getBoundingClientRect().top - top
  }
  function resized() {
    if (width === journal.clientWidth && height === journal.clientHeight) return
    width = journal.clientWidth
    height = journal.clientHeight
    if (anchor) journal.scrollTop += anchor.getBoundingClientRect().top - Math.max(0, journal.getBoundingClientRect().top) - offset
    remember()
  }
  const scrolled = () => {
    if (width === journal.clientWidth && height === journal.clientHeight) remember()
  }
  resized()
  const observer = new ResizeObserver(resized)
  observer.observe(journal)
  journal.addEventListener('scroll', scrolled, {passive:true})
  window.addEventListener('scroll', scrolled, {passive:true})
  return () => {
    observer.disconnect()
    journal.removeEventListener('scroll', scrolled)
    window.removeEventListener('scroll', scrolled)
  }
}

async function paint(element, text, current, onFrame, scene, typewriter, signal) {
  const duration = scene ? Math.min(7800, 250 + text.length * 38) : Math.min(1650, 100 + text.length * 11)
  const start = performance.now()
  let printed = 0
  if (!reduced.matches) await untilSkipped(signal, done => {
    let frameId
    function frame(now) {
      if (current !== generation || !element.isConnected) return done()
      const progress = reduced.matches ? 1 : Math.min(1, (now - start) / duration)
      const length = Math.ceil(text.length * progress)
      if (length > printed) {
        if (typewriter && !reduced.matches && text.slice(printed,length).trim()) typeKey()
        element.textContent = text.slice(0, length)
        printed = length
      }
      onFrame?.()
      if (progress === 1) done()
      else frameId = requestAnimationFrame(frame)
    }
    frameId = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(frameId)
  })
  if (printed < text.length && current === generation && element.isConnected) {
    element.textContent = text
    onFrame?.()
  }
}

export function reveal(parts, {scene=false, typewriter=false, onFrame, onInjury, onComplete}={}) {
  const current = generation
  queue = queue.then(async () => {
    const row = parts[0][0].closest('.entry')
    if (current !== generation || !row?.isConnected) return
    const panel = row.closest('.chat')
    const previousFocus = document.activeElement
    const playback = new AbortController()
    const signal = playback.signal
    try {
      if (scene) setReadingScene(true)
      if (scene || !reduced.matches) {
        setAdvance('Показать целиком', () => playback.abort())
        row.classList.add('reading-event')
        document.body.classList.add('reading')
        const bounds = panel.getBoundingClientRect()
        if (bounds.bottom <= 0 || bounds.top >= innerHeight) panel.scrollIntoView({block:'start'})
        if (!reduced.matches) await pause(scene ? 420 : 200, signal)
      }
      for (const [i,[element,text]] of parts.entries()) {
        if (scene && i && !reduced.matches) await pause(550, signal)
        if (current !== generation || !row.isConnected) break
        if(element.classList.contains('injury')){
          if (!reduced.matches) await pause(450, signal)
          if(current !== generation || !row.isConnected) break
          element.textContent = text
          soundInjury()
          onInjury?.()
          onFrame?.()
          if (!reduced.matches) panel.animate([
            {boxShadow:'inset 0 0 2.5rem #bc382a99',borderColor:'#e38174'},
            {boxShadow:'inset 0 0 2.5rem transparent'}
          ], {duration:650,easing:'ease-out'})
        } else {
          await paint(element,text,current,onFrame,scene,typewriter,signal)
        }
      }
      if (current !== generation || !row.isConnected) return
      if (scene) {
        const releasePlace = keepReadingPlace(row)
        await new Promise(resolve => {
          setAdvance('Продолжить', resolve)
          continueButton.focus({preventScroll:true})
        })
        releasePlace()
      }
      if (current===generation && row.isConnected) onComplete?.()
    } finally {
      if (current===generation) {
        const restore = document.activeElement === continueButton
        setAdvance(null, null)
        if (scene) setReadingScene(false)
        if (restore && previousFocus?.isConnected) previousFocus.focus({preventScroll:true})
        document.body.classList.remove('reading')
        row.classList.remove('reading-event')
      }
    }
  })
}
