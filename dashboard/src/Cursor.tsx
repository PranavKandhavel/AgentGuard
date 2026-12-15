import { useEffect, useRef } from 'react'

// The animated cursor: a dot that sticks to the mouse, a ring that trails
// behind it, a ripple on click, a spotlight in the background, a glow on
// cards and "magnetic" buttons.
//
// Performance: the mouse moves ~60-120 times a second. Putting x/y in React
// STATE would redraw the whole page each time. Instead we write straight to
// element.style inside requestAnimationFrame (the browser's "next frame"
// callback). React draws the two divs once and never again.
//
// Accessibility: switched off on touch screens (no mouse) and when the user
// asked the system for reduced motion. The real cursor then stays.

type Variant = 'default' | 'link' | 'approve' | 'reject' | 'text'

/** Which look the ring should have over this element. */
function variantFor(target: Element | null): Variant {
  const el = target?.closest<HTMLElement>('[data-cursor], button, a, input, textarea')
  if (!el) return 'default'
  if (el.dataset.cursor) return el.dataset.cursor as Variant
  if (el.matches('input, textarea')) return 'text'
  if (el instanceof HTMLButtonElement && el.disabled) return 'default'
  return 'link'
}

const TRAIL = 0.18    // how fast the ring catches up per frame (0..1): lower = lazier
const MAGNET = 0.25   // how far magnetic buttons lean toward the cursor

export function Cursor() {
  const dot = useRef<HTMLDivElement>(null)
  const ring = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const hasMouse = window.matchMedia('(pointer: fine)').matches
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (!hasMouse || calm || !dot.current || !ring.current) return
    const dotEl = dot.current
    const ringEl = ring.current
    const root = document.documentElement
    // CSS hides the system cursor only now. 'cursor-away' keeps ours hidden
    // until the first mouse move, so it does not sit in the middle of the screen.
    root.classList.add('custom-cursor', 'cursor-away')

    let x = window.innerWidth / 2
    let y = window.innerHeight / 2
    let ringX = x
    let ringY = y
    let frame = 0
    let magnetic: HTMLElement | null = null

    function releaseMagnet() {
      magnetic?.style.removeProperty('--mag-x')
      magnetic?.style.removeProperty('--mag-y')
      magnetic = null
    }

    function onMove(event: PointerEvent) {
      x = event.clientX
      y = event.clientY
      dotEl.style.transform = `translate(${x}px, ${y}px)`
      root.style.setProperty('--mx', `${x}px`) // the background spotlight follows
      root.style.setProperty('--my', `${y}px`)
      root.classList.remove('cursor-away')

      const target = event.target instanceof Element ? event.target : null
      ringEl.dataset.variant = variantFor(target)

      // Card glow: tell the card where the cursor is, relative to itself.
      const card = target?.closest<HTMLElement>('.glow-card')
      if (card) {
        const box = card.getBoundingClientRect()
        card.style.setProperty('--gx', `${x - box.left}px`)
        card.style.setProperty('--gy', `${y - box.top}px`)
      }

      // Magnetic buttons lean toward the cursor while it is over them.
      const magnet = target?.closest<HTMLElement>('.magnetic') ?? null
      if (magnet !== magnetic) releaseMagnet()
      if (magnet && !(magnet instanceof HTMLButtonElement && magnet.disabled)) {
        const box = magnet.getBoundingClientRect()
        magnet.style.setProperty('--mag-x', `${(x - box.left - box.width / 2) * MAGNET}px`)
        magnet.style.setProperty('--mag-y', `${(y - box.top - box.height / 2) * MAGNET}px`)
        magnetic = magnet
      }
    }

    function onDown() {
      ringEl.classList.add('pressed')
      // A ripple: a short-lived element that removes itself after its animation.
      const ripple = document.createElement('span')
      ripple.className = 'cursor-ripple'
      ripple.style.transform = `translate(${x}px, ${y}px)`
      ripple.addEventListener('animationend', () => ripple.remove())
      document.body.appendChild(ripple)
    }

    const onUp = () => ringEl.classList.remove('pressed')
    // The page can change under a still mouse (a tab switch, a card vanishing):
    // pointerover fires then too, so the ring's look stays right.
    const onOver = (event: PointerEvent) => {
      ringEl.dataset.variant = variantFor(event.target instanceof Element ? event.target : null)
    }
    const onLeave = () => { root.classList.add('cursor-away'); releaseMagnet() }

    // Every frame, move the ring a fraction of the way to the mouse: that is the trail.
    function tick() {
      ringX += (x - ringX) * TRAIL
      ringY += (y - ringY) * TRAIL
      ringEl.style.transform = `translate(${ringX}px, ${ringY}px)`
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)

    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerdown', onDown)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointerover', onOver)
    document.documentElement.addEventListener('pointerleave', onLeave)

    // Cleanup when the component goes away: stop the loop, remove listeners.
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerdown', onDown)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointerover', onOver)
      document.documentElement.removeEventListener('pointerleave', onLeave)
      releaseMagnet()
      root.classList.remove('custom-cursor', 'cursor-away')
    }
  }, [])

  return (
    <>
      <div ref={ring} className="cursor-ring" aria-hidden="true" />
      <div ref={dot} className="cursor-dot" aria-hidden="true" />
    </>
  )
}
