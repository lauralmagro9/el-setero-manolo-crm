import { get, set } from 'idb-keyval'

/** Where a recording goes: a CRM voice note (an interaction), a personal voice memo or a blog article. */
export type RecordingTarget = 'interaction' | 'memo' | 'article'

/** A recording that could not be uploaded yet; kept in the browser until the server confirms it. */
export interface PendingRecording {
  id: string
  blob: Blob
  mimeType: string
  createdAt: string
  /** Recordings saved before memos existed have no target: they are CRM voice notes. */
  target?: RecordingTarget
  /** Only for blog articles: the article the recording belongs to. */
  articleId?: string
  /** Only for CRM voice notes. */
  fields?: { company_id?: string; contact_id?: string; type: string; occurred_at: string }
  error?: string
}

const KEY = 'pending-recordings'

async function listAll(): Promise<PendingRecording[]> {
  return (await get<PendingRecording[]>(KEY)) ?? []
}

/** The pending recordings of one destination (for articles, of one article when `articleId` is given). */
export async function listPending(target: RecordingTarget = 'interaction', articleId?: string): Promise<PendingRecording[]> {
  return (await listAll()).filter((p) => (p.target ?? 'interaction') === target && (!articleId || p.articleId === articleId))
}

export async function addPending(item: PendingRecording): Promise<void> {
  await set(KEY, [...(await listAll()).filter((p) => p.id !== item.id), item])
}

export async function removePending(id: string): Promise<void> {
  await set(KEY, (await listAll()).filter((p) => p.id !== id))
}
