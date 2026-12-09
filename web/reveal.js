const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
let queue = Promise.resolve()
let generation = 0

export function resetReveal() {
  generation++
  queue = Promise.resolve()
  document.querySelectorAll('.scene-transition, .reading-event').forEach(element=>{
    element.classList.remove('scene-transition','reading-event')
  })
}

const pause = ms => new Promise(resolve=>setTimeout(resolve, ms))

function paint(element, text, current, onFrame, scene) {
  const duration = scene ? Math.min(7800, 250 + text.length * 38) : Math.min(1650, 100 + text.length * 11)
  const start = performance.now()
  return new Promise(resolve => {
    function frame(now) {
      if (current !== generation || !element.isConnected) return resolve()
      const progress = reduced.matches ? 1 : Math.min(1, (now - start) / duration)
      element.textContent = text.slice(0, Math.ceil(text.length * progress))
      onFrame?.()
      if (progress === 1) resolve()
      else requestAnimationFrame(frame)
    }
    requestAnimationFrame(frame)
  })
}

export function reveal(parts, {scene=false, onFrame}={}) {
  const current = generation
  queue = queue.then(async () => {
    const row = parts[0][0].closest('.entry')
    if (current !== generation || !row?.isConnected) return
    const panel = row.closest('.chat')
    try {
      if (scene && !reduced.matches) {
        row.classList.add('reading-event')
        panel.classList.add('scene-transition')
        const bounds = panel.getBoundingClientRect()
        if (bounds.bottom <= 0 || bounds.top >= innerHeight) panel.scrollIntoView({block:'start'})
        await pause(420)
      }
      for (const [i,[element,text]] of parts.entries()) {
        if (scene && i && !reduced.matches) await pause(550)
        if (current !== generation || !row.isConnected) break
        await paint(element,text,current,onFrame,scene)
      }
      if (scene && !reduced.matches && current===generation) await pause(450)
    } finally {
      if (scene && current===generation) {
        panel.classList.remove('scene-transition')
        row.classList.remove('reading-event')
      }
    }
  })
}
