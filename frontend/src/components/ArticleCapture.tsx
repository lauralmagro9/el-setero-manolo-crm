import { useQueryClient } from '@tanstack/react-query'
import { Camera, CheckCircle2, ExternalLink, ImagePlus, Mic, Pause, Play, RotateCcw, Square, Trash2, Undo2 } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import DeleteButton from '@/components/DeleteButton'
import SectionTabs from '@/components/SectionTabs'
import { Badge, Button, Card, ErrorMessage, PageHeader, Spinner } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { ARTICLE_STATUS } from '@/lib/articles'
import { useApiMutation, useArticle, useArticlePhoto } from '@/lib/hooks'
import { preparePhoto } from '@/lib/images'
import { addPending, listPending, removePending, type PendingRecording } from '@/lib/pendingRecordings'
import { uploadArticleRecording } from '@/lib/recordings'
import { BLOG_TABS } from '@/lib/sections'
import type { Article } from '@/lib/types'
import { useRecorder } from '@/lib/useRecorder'
import { formatClock, formatDateTime } from '@/lib/utils'

/** What the screen shows before the first photo or audio: the draft is only created in the server on first use. */
const EMPTY_DRAFT: Article = {
  id: '', status: 'borrador', created_at: '', finished_at: null, published_at: null, wp_post_id: null,
  wp_post_link: null, merged: false, has_image: false, image_filename: null, recordings: [],
}

/** Audio player for a Blob; the object URL is created once and released on unmount. */
function BlobAudio({ blob }: { blob: Blob }) {
  const url = useMemo(() => URL.createObjectURL(blob), [blob])
  useEffect(() => () => URL.revokeObjectURL(url), [url])
  return <audio controls src={url} className="w-full" />
}

/** The article's photo (downloaded with the user's token, so it cannot be a plain <img src>). */
function Photo({ article }: { article: Article }) {
  const photo = useArticlePhoto(article)
  const url = useMemo(() => (photo.data ? URL.createObjectURL(photo.data) : null), [photo.data])
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])
  if (photo.isLoading) return <Spinner />
  return url ? <img src={url} alt="Foto del artículo" className="max-h-72 w-full rounded-lg object-cover" /> : null
}

/**
 * Record one blog article: one or several audios (each is transcribed when it is added), a photo from the
 * gallery or the camera (before or after recording) and the finish button. The daily task writes the
 * article from the transcripts and leaves it in WordPress, pending review.
 *
 * Without `articleId` it is the "new article" screen: nothing exists in the server until the first photo
 * or audio is added, and once the article is finished the screen is ready for the next one. With an
 * `articleId` it edits (or shows) that article.
 */
export default function ArticleCapture({ articleId: initialId }: { articleId?: string }) {
  const isNew = initialId === undefined
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [id, setId] = useState(initialId)
  const article = useArticle(id)
  const [uploading, setUploading] = useState(false)
  const [added, setAdded] = useState(false)
  const [sent, setSent] = useState(false)
  const [pending, setPending] = useState<PendingRecording[]>([])
  const [retrying, setRetrying] = useState<string | null>(null)
  const [photoBusy, setPhotoBusy] = useState(false)
  const [photoError, setPhotoError] = useState<unknown>(null)
  const galleryInput = useRef<HTMLInputElement>(null)
  const cameraInput = useRef<HTMLInputElement>(null)
  const { phase, seconds, blob, audioUrl, error, setError, start: startRecording, stop, togglePause, discard } = useRecorder()

  const refreshPending = useCallback(
    () => (id ? listPending('article', id).then(setPending).catch(() => setPending([])) : Promise.resolve(setPending([]))), [id],
  )
  useEffect(() => { refreshPending() }, [refreshPending])
  const refreshArticle = () => queryClient.invalidateQueries({ queryKey: ['articles'] })

  /** Id of the article being worked on; the draft is created the first time something is added to it. */
  async function ensureArticle(): Promise<string> {
    if (id) return id
    const created = await api<Article>('/articles', { method: 'POST' })
    queryClient.setQueryData(['articles', created.id], created)
    setId(created.id)
    return created.id
  }

  /** Back to an empty "new article" screen. */
  function reset() {
    setId(undefined)
    setAdded(false)
    setPending([])
  }

  const finish = useApiMutation(() => api<Article>(`/articles/${id}/finish`, { method: 'POST' }))
  const reopen = useApiMutation(() => api<Article>(`/articles/${id}/reopen`, { method: 'POST' }))
  const removePhoto = useApiMutation(() => api<Article>(`/articles/${id}/image`, { method: 'DELETE' }))

  if (id && article.isLoading && !article.data) return <Spinner />
  if (id && !article.data) return <ErrorMessage error={article.error ?? new Error('Artículo no encontrado')} />
  const a = id ? article.data! : EMPTY_DRAFT
  const editable = a.status === 'borrador'

  function start() {
    setAdded(false)
    setSent(false)
    return startRecording()
  }

  async function send() {
    if (!blob) return
    setUploading(true)
    setError(null)
    let articleId: string
    try {
      articleId = await ensureArticle()
    } catch (e) {
      // The article could not be created: the audio stays on the screen so it can be sent again
      setError(e)
      setUploading(false)
      return
    }
    const rec: PendingRecording = {
      id: crypto.randomUUID(), blob, mimeType: blob.type, createdAt: new Date().toISOString(), target: 'article', articleId,
    }
    try {
      await uploadArticleRecording(rec)
      setAdded(true)
      refreshArticle()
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
      await uploadArticleRecording(rec)
      await removePending(rec.id) // only now, once the server confirmed it
      setAdded(true)
      refreshArticle()
    } catch (e) {
      await addPending({ ...rec, error: e instanceof ApiError || e instanceof Error ? e.message : 'Error' })
    } finally {
      setRetrying(null)
      refreshPending()
    }
  }

  async function uploadPhoto(file: File | undefined) {
    if (!file) return
    setPhotoBusy(true)
    setPhotoError(null)
    try {
      const articleId = await ensureArticle()
      const form = new FormData()
      form.append('image', await preparePhoto(file))
      await api<Article>(`/articles/${articleId}/image`, { method: 'PUT', body: form })
      queryClient.invalidateQueries({ queryKey: ['article-photo'] })
      refreshArticle()
    } catch (e) {
      setPhotoError(e)
    } finally {
      setPhotoBusy(false)
    }
  }

  function finishArticle() {
    if (!confirm('¿Terminar el artículo? Ya no podrás añadir audios salvo que lo vuelvas a abrir.')) return
    finish.mutate(undefined, { onSuccess: () => { if (isNew) { reset(); setSent(true) } } })
  }

  return (
    <>
      <PageHeader title={isNew ? 'Blog' : 'Artículo'}
        actions={!isNew && <Badge tone={ARTICLE_STATUS[a.status].tone}>{ARTICLE_STATUS[a.status].label}</Badge>} />
      {isNew && <SectionTabs tabs={BLOG_TABS} />}
      <div className="mx-auto flex max-w-xl flex-col gap-4">
        {sent && (
          <Card className="flex items-start gap-3 border-primary">
            <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-primary" />
            <p className="text-sm font-semibold">Artículo terminado. La próxima tarea lo redactará y lo dejará en WordPress para que lo revises.</p>
          </Card>
        )}
        {added && (
          <Card className="flex items-start gap-3 border-primary">
            <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-primary" />
            <p className="text-sm font-semibold">Audio añadido. Puedes grabar otro o terminar el artículo.</p>
          </Card>
        )}
        {a.status === 'publicado' && a.wp_post_link && (
          <Card className="flex flex-col gap-2 border-primary">
            <p className="text-sm font-semibold">
              {a.merged ? 'El artículo se fusionó en un post que ya estaba publicado' : 'El artículo ya está en WordPress pendiente de revisión'}
              {a.published_at && ` (${formatDateTime(a.published_at)})`}.
            </p>
            <a href={a.wp_post_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-sm font-semibold text-primary underline">
              <ExternalLink className="size-4" /> Abrir en WordPress
            </a>
          </Card>
        )}
        {a.status === 'terminado' && (
          <Card className="text-sm">Terminado. La próxima tarea lo redactará y lo dejará en WordPress para que lo revises.</Card>
        )}

        {editable && (
          <>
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
              {phase === 'idle' && <p className="text-center text-sm text-muted">Pulsa para grabar. Puedes añadir varios audios al mismo artículo.</p>}

              {phase === 'review' && audioUrl && (
                <div className="flex w-full flex-col gap-4">
                  <audio controls src={audioUrl} className="w-full" />
                  <div className="flex gap-3">
                    <Button variant="outline" onClick={discard} disabled={uploading}><Trash2 className="size-4" /> Descartar</Button>
                    <Button className="flex-1" onClick={send} loading={uploading}>Transcribir y añadir</Button>
                  </div>
                  {uploading && <p className="text-center text-sm text-muted">Transcribiendo… puede tardar unos segundos.</p>}
                </div>
              )}
            </Card>
          </>
        )}

        <section>
          <h2 className="mb-2 font-semibold">Foto</h2>
          <Card className="flex flex-col gap-3">
            {a.has_image && <Photo article={a} />}
            {!a.has_image && <p className="text-sm text-muted">Sin foto. Puedes añadirla ahora o después de grabar.</p>}
            {editable && (
              <>
                <input ref={galleryInput} type="file" accept="image/*" hidden onChange={(e) => { uploadPhoto(e.target.files?.[0]); e.target.value = '' }} />
                <input ref={cameraInput} type="file" accept="image/*" capture="environment" hidden onChange={(e) => { uploadPhoto(e.target.files?.[0]); e.target.value = '' }} />
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" loading={photoBusy} onClick={() => galleryInput.current?.click()}>
                    <ImagePlus className="size-4" /> {a.has_image ? 'Cambiar de la galería' : 'Elegir de la galería'}
                  </Button>
                  <Button variant="outline" disabled={photoBusy} onClick={() => cameraInput.current?.click()}>
                    <Camera className="size-4" /> Hacer foto
                  </Button>
                  {a.has_image && (
                    <Button variant="ghost" loading={removePhoto.isPending} onClick={() => removePhoto.mutate(undefined)}>
                      <Trash2 className="size-4" /> Quitar
                    </Button>
                  )}
                </div>
              </>
            )}
            <ErrorMessage error={photoError ?? removePhoto.error} />
          </Card>
        </section>

        {editable && pending.length > 0 && (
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

        {a.recordings.length > 0 && (
          <section>
            <h2 className="mb-2 font-semibold">Audios ({a.recordings.length})</h2>
            <div className="flex flex-col gap-3">
              {a.recordings.map((r) => (
                <Card key={r.id} className="flex flex-col gap-2">
                  <div className="flex items-center justify-between gap-2 text-xs text-muted">
                    <span>Audio {r.position} · {formatDateTime(r.recorded_at)}</span>
                    {editable && (
                      <DeleteButton iconOnly path={`/articles/${a.id}/recordings/${r.id}`} label="Borrar audio"
                        confirmText="¿Borrar este audio? No se podrá recuperar." />
                    )}
                  </div>
                  <p className="whitespace-pre-wrap text-sm">{r.transcript}</p>
                </Card>
              ))}
            </div>
          </section>
        )}

        <ErrorMessage error={finish.error ?? reopen.error} />
        <div className="flex flex-wrap gap-3">
          {editable && (
            <Button className="flex-1" loading={finish.isPending} disabled={a.recordings.length === 0 || pending.length > 0 || phase !== 'idle'}
              onClick={finishArticle}>
              <CheckCircle2 className="size-4" /> Terminar artículo
            </Button>
          )}
          {a.status === 'terminado' && (
            <Button variant="outline" loading={reopen.isPending} onClick={() => reopen.mutate(undefined)}>
              <Undo2 className="size-4" /> Volver a borrador
            </Button>
          )}
          {id && a.status !== 'publicado' && (
            <DeleteButton path={`/articles/${a.id}`} label="Borrar artículo" onDone={() => (isNew ? reset() : navigate('/blog/borradores'))}
              confirmText="¿Borrar este artículo con todos sus audios? No llegará al blog." />
          )}
        </div>
        {editable && a.recordings.length === 0 && (
          <p className="text-center text-xs text-muted">Para terminar el artículo hace falta al menos un audio.</p>
        )}
      </div>
    </>
  )
}
