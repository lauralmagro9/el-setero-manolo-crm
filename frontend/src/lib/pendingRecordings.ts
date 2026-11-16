import { get, set } from 'idb-keyval'

/** Where a recording goes: a CRM voice note (an interaction) or a personal voice memo. */
export type RecordingTarget = 'interaction' | 'memo'

/** A recording that could not be uploaded yet; kept in the browser until the server confirms it. */
export interface PendingRecording {
  id: string
  blob: Blob
  mimeType: string
  createdAt: string
  /** Recordings saved before memos existed have no target: they are CRM voice notes. */
  target?: RecordingTarget
  /** Only for CRM voice notes. */
  fields?: { company_id?: string; contact_id?: string; type: string; occurred_at: string }
  error?: string
}

const KEY = 'pending-recordings'

async function listAll(): Promise<PendingRecording[]> {
  return (await get<PendingRecording[]>(KEY)) ?? []
}

/** The pending recordings of one destination. */
export async function listPending(target: RecordingTarget = 'interaction'): Promise<PendingRecording[]> {
  return (await listAll()).filter((p) => (p.target ?? 'interaction') === target)
}

export async function addPending(item: PendingRecording): Promise<void> {
  await set(KEY, [...(await listAll()).filter((p) => p.id !== item.id), item])
}

export async function removePending(id: string): Promise<void> {
  await set(KEY, (await listAll()).filter((p) => p.id !== id))
}
