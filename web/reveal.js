const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
let queue = Promise.resolve()
let generation = 0

export function resetReveal() {
  generation++
  queue = Promise.resolve()
  document.body.classList.remove('scene-transition')
}

function paint(element, text, current, onFrame) {
  const duration = Math.min(1650, 100 + text.length * 11)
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
    if (current !== generation || !parts[0][0].isConnected) return
    if (scene && !reduced.matches) {
      const panel = document.querySelector('.situation')
      const bounds = panel.getBoundingClientRect()
      if (bounds.bottom <= 0 || bounds.top >= innerHeight) panel.scrollIntoView({block:'start'})
      for (const [element] of parts) element.textContent = ''
      document.body.classList.add('scene-transition')
    }
    try {
      for (const [element, text] of parts) {
        if (current !== generation) break
        await paint(element, text, current, onFrame)
      }
    } finally {
      if (scene && current === generation) document.body.classList.remove('scene-transition')
    }
  })
}
