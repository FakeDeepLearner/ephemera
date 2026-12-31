import { useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react'
import { cn } from 'cn'
import { motion, useMotionValueEvent, useScroll, useTransform } from 'motion/react'
import { Veil } from '@/components/brand/Veil'

const STEPS = [
  { title: 'You write it', text: 'Add the people it is for, and choose when it expires.', status: 'Only you can see this', isClosed: false },
  { title: 'It travels sealed', text: 'The email holds a link and nothing else. The message stays here, behind the veil.', status: 'Waiting for the password', isClosed: true },
  { title: 'They open it', text: 'The password goes to their own inbox, once. It lifts the veil.', status: 'Opened by Maria', isClosed: false },
  { title: 'You take it back', text: 'Revoke it, or let it expire. Then the same link opens nothing.', status: 'Revoked by you', isClosed: true },
]
/** Where in the scrolling each step begins, from 0 to 1. Before the first it's the headline. */
const STARTS = [0.16, 0.38, 0.58, 0.78]

/** One letter, written, sealed, opened and revoked by scrolling. */
export function Story({ hero }: { hero: ReactNode }) {
  const track = useRef<HTMLElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({ target: track, offset: ['start start', 'end end'] })
  const enter = useTransform(scrollYProgress, [0, 0.16], [0, 1])
  const seal = useTransform(scrollYProgress, [0.34, 0.46, 0.58, 0.68, 0.78, 0.9], [0, 1, 1, 0, 0, 1])
  const glow = useTransform(scrollYProgress, [0, 0.16, 0.8, 0.92], [0.7, 1, 1, 0])
  const heroOpacity = useTransform(scrollYProgress, [0, 0.09], [1, 0])
  const heroY = useTransform(scrollYProgress, [0, 0.12], [0, -90])
  const [step, setStep] = useState(-1)
  useMotionValueEvent(scrollYProgress, 'change', (at) => setStep(STARTS.filter((start) => at >= start).length - 1))

  /** Tilts the letter a little towards the mouse. */
  function tilt({ clientX, clientY, pointerType }: PointerEvent) {
    if (pointerType !== 'mouse') return
    stage.current?.style.setProperty('--tilt-x', `${(0.5 - clientY / window.innerHeight) * 7}deg`)
    stage.current?.style.setProperty('--tilt-y', `${(clientX / window.innerWidth - 0.5) * 10}deg`)
  }

  return (
    <section ref={track} className="relative h-[520svh]" onPointerMove={tilt}>
      <motion.div
        ref={stage}
        className="sticky top-0 h-svh overflow-clip"
        style={{ '--enter': enter, '--seal': seal } as CSSProperties}
      >
        <motion.div
          className={cn('absolute inset-x-0 top-[14svh] z-10', step >= 0 && 'invisible')}
          style={{ opacity: heroOpacity, y: heroY }}
        >
          {hero}
        </motion.div>

        <ol className="absolute inset-x-0 top-[13svh] mx-auto max-w-6xl px-4 sm:px-8 lg:inset-y-0 lg:top-0">
          {STEPS.map(({ title, text }, index) => (
            <li
              key={title}
              className={cn(
                'absolute inset-x-4 space-y-3 transition-[opacity,translate] duration-500 sm:inset-x-8 lg:top-1/2 lg:right-auto lg:w-[24rem] lg:-translate-y-1/2 lg:space-y-5',
                index === step ? 'opacity-100' : 'opacity-0',
              )}
            >
              <h2 className="text-4xl leading-none font-semibold tracking-tighter sm:text-6xl lg:text-7xl">{title}</h2>
              <p className="max-w-sm text-lg text-muted-foreground">{text}</p>
            </li>
          ))}
        </ol>

        <div aria-hidden="true" className="pointer-events-none absolute inset-0 flex items-center justify-center px-4">
          <div className="stage-letter relative w-full max-w-lg">
            <motion.div
              className="absolute -inset-24 bg-[radial-gradient(closest-side,var(--halo),transparent)]"
              style={{ opacity: glow }}
            />
            <div className="transition-transform duration-300 ease-out" style={{ transform: 'perspective(1200px) rotateX(var(--tilt-x, 0deg)) rotateY(var(--tilt-y, 0deg))' }}>
              <Letter status={STEPS[Math.max(step, 0)].status} isLit={!STEPS[Math.max(step, 0)].isClosed}>
                <Veil scrubbed dark={step === 3} strips={12} />
              </Letter>
            </div>
          </div>
        </div>
      </motion.div>
    </section>
  )
}

/** The same story side by side, for people who asked for less movement. */
export function StillStory({ hero }: { hero: ReactNode }) {
  return (
    <section className="mx-auto max-w-6xl px-4 pt-36 sm:px-8">
      {hero}
      <ol className="mt-24 grid gap-x-8 gap-y-16 md:grid-cols-2">
        {STEPS.map(({ title, text, status, isClosed }, index) => (
          <li key={title} className="space-y-5">
            <div aria-hidden="true"><Letter status={status} isLit={!isClosed}><Veil closed={isClosed} dark={index === 3} strips={12} /></Letter></div>
            <h2 className="text-3xl font-semibold tracking-tight">{title}</h2>
            <p className="max-w-sm text-lg text-muted-foreground">{text}</p>
          </li>
        ))}
      </ol>
    </section>
  )
}

function Letter({ status, isLit, children }: { status: string; isLit: boolean; children: ReactNode }) {
  return (
    <div className="surface overflow-hidden rounded-3xl">
      <div className="relative h-72 overflow-hidden p-7 text-left sm:h-80 sm:p-10">
        <p className="text-3xl font-semibold tracking-tight">The spare key</p>
        <p className="mt-5 text-lg leading-relaxed text-muted-foreground sm:text-xl">
          It's with Mrs. Okafor on the second floor. The alarm code is <span className="font-medium text-foreground">4821</span>.
        </p>
        <p className="mt-4 text-lg leading-relaxed text-muted-foreground sm:text-xl">Water the ferns, please!</p>
        {children}
      </div>
      <div className="flex items-center gap-3 border-t px-7 py-5 text-sm font-medium sm:px-10">
        <span className={cn('size-2.5 rounded-full transition-all duration-500', isLit ? 'bg-primary shadow-[0_0_14px_2px_var(--halo)]' : 'bg-muted-foreground/50')} />
        {status}
      </div>
    </div>
  )
}
