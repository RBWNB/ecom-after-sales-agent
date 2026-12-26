import { ref, computed, watch } from 'vue'

const media = matchMedia('(prefers-reduced-motion: reduce)')
const reduced = ref(media.matches)
media.onchange = event => { reduced.value = event.matches }
export const muted = ref(false)
export const enabled = computed(() => !muted.value && !reduced.value)
export const ease = 'cubic-bezier(.22,1,.36,1)'
const running = new Set()
watch(enabled, on => {
  if (!on) for (const effect of running) effect.cancel()
})

export function play(node, frames, duration = 170, options = {}) {
  if (!enabled.value || !node?.animate) return
  const effect = node.animate(frames, {duration, easing:ease, ...options})
  running.add(effect)
  effect.finished.then(() => running.delete(effect), () => running.delete(effect))
  return effect
}

export function center(node) {
  const {left, top, width, height} = node.getBoundingClientRect()
  return {x:left + width/2, y:top + height/2, width}
}

// Detached decoration never captures clicks. Cancellation also removes it.
export function particle(kind, point, frames, duration, options, label = '') {
  if (!enabled.value) return
  const dot = document.createElement('i')
  dot.className = 'particle ' + kind
  dot.textContent = label
  dot.setAttribute('aria-hidden', 'true')
  Object.assign(dot.style, {left:point.x+'px', top:point.y+'px'})
  document.body.append(dot)
  const effect = play(dot, frames, duration, options)
  if (effect) effect.onfinish = effect.oncancel = () => dot.remove()
  else dot.remove()
}
