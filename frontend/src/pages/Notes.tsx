import { useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Mic, Pause, Play, RotateCcw, Square, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import DeleteButton from '@/components/DeleteButton'
import { Badge, Button, Card, EmptyState, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { ApiError } from '@/lib/api'
import { useVoiceMemos } from '@/lib/hooks'
import { addPending, listPending, removePending, type PendingRecording } from '@/lib/pendingRecordings'
import { uploadVoiceMemo } from '@/lib/recordings'
import { useRecorder } from '@/lib/useRecorder'
import { formatClock, formatDateTime } from '@/lib/utils'

/** Audio player for a Blob; the object URL is created once and released on unmount. */
function BlobAudio({ blob }: { blob: Blob }) {
  const url = useMemo(() => URL.createObjectURL(blob), [blob])
  useEffect(() => () => URL.revokeObjectURL(url), [url])
  return <audio controls src={url} className="w-full" />
}

/**
 * Personal voice notes. They are not CRM data: each one is transcribed and saved on its own, and a
 * daily task polishes the pending ones and publishes them in the dashboard's notes section.
 */
export default function NotesPage() {
  const queryClient = useQueryClient()
  const memos = useVoiceMemos()
  const [uploading, setUploading] = useState(false)
  const [saved, setSaved] = useState(false)
  const [pending, setPending] = useState<PendingRecording[]>([])
  const [retrying, setRetrying] = useState<string | null>(null)
  const { phase, seconds, blob, audioUrl, error, setError, start: startRecording, stop, togglePause, discard } = useRecorder()

  const refreshPending = useCallback(() => listPending('memo').then(setPending).catch(() => setPending([])), [])
  useEffect(() => { refreshPending() }, [refreshPending])

  function start() {
    setSaved(false)
    return startRecording()
  }

  async function send() {
    if (!blob) return
    setUploading(true)
    setError(null)
    const rec: PendingRecording = {
      id: crypto.randomUUID(), blob, mimeType: blob.type, createdAt: new Date().toISOString(), target: 'memo',
    }
    try {
      await uploadVoiceMemo(rec)
      setSaved(true)
      queryClient.invalidateQueries({ queryKey: ['voice-memos'] })
      discard()
    } catch (e) {
      // Keep the audio in the browser so nothing is lost; it can be retried later
      await addPending({ ...rec, error: e instanceof Error ? e.message : 'Error desconocido' })
      await refreshPending()
      discard()
      setError(e)
    } finally {
      setUploading(false)
    }
  }

  async function retry(rec: PendingRecording) {
    setRetrying(rec.id)
    try {
      await uploadVoiceMemo(rec)
      await removePending(rec.id) // only now, once the server confirmed it
      setSaved(true)
      queryClient.invalidateQueries({ queryKey: ['voice-memos'] })
    } catch (e) {
      await addPending({ ...rec, error: e instanceof ApiError || e instanceof Error ? e.message : 'Error' })
    } finally {
      setRetrying(null)
      refreshPending()
    }
  }

  return (
    <>
      <PageHeader title="Notas de voz" />
      <div className="mx-auto flex max-w-xl flex-col gap-4">
        {saved && (
          <Card className="flex items-start gap-3 border-primary">
            <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-primary" />
            <p className="text-sm font-semibold">Nota guardada. Mañana aparecerá pulida en el panel de notas.</p>
          </Card>
        )}
        {error != null && (
          <ErrorMessage error={error instanceof ApiError && error.status === 502
            ? new Error(`${error.message}. La grabación se ha guardado en este dispositivo: puedes reintentarla abajo.`) : error} />
        )}

        <Card className="flex flex-col items-center gap-5 py-8">
          <p className="font-mono text-5xl tabular-nums" aria-live="off">{formatClock(seconds)}</p>

          {phase === 'idle' && (
            <button onClick={start} aria-label="Empezar a grabar" className="flex size-24 items-center justify-center rounded-full bg-accent text-accent-foreground shadow-lg hover:bg-accent-strong">
              <Mic className="size-10" />
            </button>
          )}
          {(phase === 'recording' || phase === 'paused') && (
            <div className="flex items-center gap-4">
              <Button variant="outline" onClick={togglePause} aria-label={phase === 'paused' ? 'Reanudar' : 'Pausar'}>
                {phase === 'paused' ? <Play className="size-5" /> : <Pause className="size-5" />}
                {phase === 'paused' ? 'Reanudar' : 'Pausar'}
              </Button>
              <Button variant="danger" onClick={stop} aria-label="Terminar grabación"><Square className="size-5" /> Terminar</Button>
            </div>
          )}
          {phase === 'recording' && <p className="flex items-center gap-2 text-sm text-danger"><span className="size-2.5 animate-pulse rounded-full bg-danger" /> Grabando…</p>}
          {phase === 'idle' && <p className="text-center text-sm text-muted">Pulsa para grabar una idea. No se guarda en el CRM.</p>}

          {phase === 'review' && audioUrl && (
            <div className="flex w-full flex-col gap-4">
              <audio controls src={audioUrl} className="w-full" />
              <div className="flex gap-3">
                <Button variant="outline" onClick={discard} disabled={uploading}><Trash2 className="size-4" /> Descartar</Button>
                <Button className="flex-1" onClick={send} loading={uploading}>Transcribir y guardar</Button>
              </div>
              {uploading && <p className="text-center text-sm text-muted">Transcribiendo… puede tardar unos segundos.</p>}
            </div>
          )}
        </Card>

        {pending.length > 0 && (
          <section>
            <h2 className="mb-2 font-semibold">Grabaciones pendientes de enviar</h2>
            <div className="flex flex-col gap-3">
              {pending.map((p) => (
                <Card key={p.id} className="flex flex-col gap-2">
                  <BlobAudio blob={p.blob} />
                  {p.error && <p className="text-xs text-danger">{p.error}</p>}
                  <div className="flex gap-2">
                    <Button loading={retrying === p.id} onClick={() => retry(p)}><RotateCcw className="size-4" /> Reintentar</Button>
                    <Button variant="outline" disabled={retrying === p.id}
                      onClick={() => confirm('¿Descartar esta grabación? No se podrá recuperar.') && removePending(p.id).then(refreshPending)}>
                      <Trash2 className="size-4" /> Descartar
                    </Button>
                  </div>
                </Card>
              ))}
            </div>
          </section>
        )}

        <section>
          <h2 className="mb-2 font-semibold">Últimas notas</h2>
          <ErrorMessage error={memos.error} />
          {memos.isLoading ? <Spinner /> : memos.data?.items.length === 0 ? <EmptyState>Todavía no has grabado ninguna nota.</EmptyState> : (
            <div className="flex flex-col gap-3">
              {memos.data?.items.map((m) => (
                <Card key={m.id} className="flex flex-col gap-2">
                  <div className="flex items-center justify-between gap-2 text-xs text-muted">
                    <span>{formatDateTime(m.recorded_at)}</span>
                    <Badge tone={m.export_status === 'pendiente' ? 'yellow' : 'green'}>
                      {m.export_status === 'pendiente' ? 'Pendiente de procesar' : 'Enviada al panel'}
                    </Badge>
                  </div>
                  <p className="whitespace-pre-wrap text-sm">{m.transcript}</p>
                  {m.export_status === 'pendiente' && (
                    <div className="self-end">
                      <DeleteButton iconOnly path={`/voice-memos/${m.id}`} label="Borrar nota"
                        confirmText="¿Borrar esta nota? No llegará al panel de notas." />
                    </div>
                  )}
                </Card>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  )
}
