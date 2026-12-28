import { useEffect, useState } from 'react'
import { Button } from './ui'

const CHECK_EVERY_MS = 30 * 60 * 1000

/**
 * Keeps the open app up to date. The service worker first shows the copy saved on the device and then fetches
 * the published version: when it arrives the page reloads by itself if nobody has touched it yet; otherwise
 * it asks, so nothing being typed is lost.
 */
export default function UpdateNotice() {
  const [ready, setReady] = useState(false)
  useEffect(() => {
    const worker = navigator.serviceWorker
    if (!worker) return
    let touched = false
    let controlled = worker.controller !== null // false on the first visit: there is no old version to replace
    const touch = () => { touched = true }
    const changed = () => {
      if (controlled && !touched) window.location.reload()
      else if (controlled) setReady(true)
      controlled = true
    }
    const check = () => {
      if (document.visibilityState === 'visible') worker.getRegistration().then((r) => r?.update()).catch(() => undefined)
    }
    window.addEventListener('pointerdown', touch)
    window.addEventListener('keydown', touch)
    worker.addEventListener('controllerchange', changed)
    document.addEventListener('visibilitychange', check)
    const timer = setInterval(check, CHECK_EVERY_MS)
    return () => {
      window.removeEventListener('pointerdown', touch)
      window.removeEventListener('keydown', touch)
      worker.removeEventListener('controllerchange', changed)
      document.removeEventListener('visibilitychange', check)
      clearInterval(timer)
    }
  }, [])
  if (!ready) return null
  return (
    <div role="status" className="fixed inset-x-4 bottom-20 z-50 mx-auto flex max-w-md items-center justify-between gap-3 rounded-xl border border-border bg-card p-3 text-sm shadow-lg">
      <span>Hay una versión nueva de la aplicación.</span>
      <Button className="min-h-9" onClick={() => window.location.reload()}>Actualizar</Button>
    </div>
  )
}
