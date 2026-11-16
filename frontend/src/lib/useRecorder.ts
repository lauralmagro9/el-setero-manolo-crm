import { useCallback, useEffect, useRef, useState } from 'react'

const MAX_SECONDS = Number(import.meta.env.VITE_MAX_RECORDING_SECONDS ?? 600)
// webm/opus on Chrome and Android, mp4/aac on iOS Safari
const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']

export type RecorderPhase = 'idle' | 'recording' | 'paused' | 'review'

/**
 * Microphone recording with pause, a safety time limit and a review step.
 *
 * Shared by the CRM voice notes and the personal voice memos. `onStart` runs when a recording
 * begins (e.g. to stamp the date). Leaving the page releases the microphone.
 */
export function useRecorder({ onStart }: { onStart?: () => void } = {}) {
  const [phase, setPhase] = useState<RecorderPhase>('idle')
  const [seconds, setSeconds] = useState(0)
  const [blob, setBlob] = useState<Blob | null>(null)
  const [audioUrl, setAudioUrl] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)

  const recorder = useRef<MediaRecorder | null>(null)
  const stream = useRef<MediaStream | null>(null)
  const chunks = useRef<Blob[]>([])
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => () => {
    window.clearInterval(timer.current)
    stream.current?.getTracks().forEach((t) => t.stop())
  }, [])
  useEffect(() => () => { if (audioUrl) URL.revokeObjectURL(audioUrl) }, [audioUrl])

  const stop = useCallback(() => {
    if (recorder.current && recorder.current.state !== 'inactive') recorder.current.stop()
    window.clearInterval(timer.current)
  }, [])

  // Safety limit: stop automatically
  useEffect(() => { if (phase === 'recording' && seconds >= MAX_SECONDS) stop() }, [phase, seconds, stop])

  async function start() {
    setError(null)
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError(new Error('Este navegador no permite grabar audio (en el móvil hace falta HTTPS).'))
      return
    }
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      setError(new Error('No se pudo acceder al micrófono. Revisa el permiso del navegador.'))
      return
    }
    const mimeType = MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m))
    const rec = new MediaRecorder(stream.current, mimeType ? { mimeType } : undefined)
    chunks.current = []
    rec.ondataavailable = (e) => e.data.size && chunks.current.push(e.data)
    rec.onstop = () => {
      stream.current?.getTracks().forEach((t) => t.stop())
      const result = new Blob(chunks.current, { type: rec.mimeType || mimeType || 'audio/webm' })
      setBlob(result)
      setAudioUrl(URL.createObjectURL(result))
      setPhase('review')
    }
    recorder.current = rec
    rec.start(1000)
    setSeconds(0)
    onStart?.()
    timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    setPhase('recording')
  }

  function togglePause() {
    const rec = recorder.current
    if (!rec) return
    if (rec.state === 'recording') {
      rec.pause(); window.clearInterval(timer.current); setPhase('paused')
    } else if (rec.state === 'paused') {
      rec.resume(); timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000); setPhase('recording')
    }
  }

  /** Throw the current recording away and go back to the start. */
  function discard() {
    setBlob(null); setAudioUrl(null); setSeconds(0); setError(null); setPhase('idle')
  }

  return { phase, seconds, blob, audioUrl, error, setError, start, stop, togglePause, discard }
}
