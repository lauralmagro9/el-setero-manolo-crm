import { api } from './api'
import type { PendingRecording } from './pendingRecordings'
import type { Article, Interaction, VoiceMemo } from './types'

/** The recording as a file the API accepts (the extension tells Groq the format). */
function audioForm(rec: PendingRecording): FormData {
  const form = new FormData()
  const ext = rec.mimeType.includes('mp4') ? 'm4a' : rec.mimeType.includes('ogg') ? 'ogg' : 'webm'
  form.append('audio', new File([rec.blob], `nota.${ext}`, { type: rec.mimeType }))
  return form
}

/** Send one recording as a CRM voice note (the API transcribes it; the audio is never stored). */
export async function uploadVoiceNote(rec: PendingRecording): Promise<Interaction> {
  const form = audioForm(rec)
  const fields = rec.fields
  if (fields) {
    form.append('type', fields.type)
    form.append('occurred_at', fields.occurred_at)
    if (fields.company_id) form.append('company_id', fields.company_id)
    if (fields.contact_id) form.append('contact_id', fields.contact_id)
  }
  return api<Interaction>('/voice-notes', { method: 'POST', body: form })
}

/** Send one recording as a personal voice memo, kept apart from the CRM. */
export async function uploadVoiceMemo(rec: PendingRecording): Promise<VoiceMemo> {
  return api<VoiceMemo>('/voice-memos', { method: 'POST', body: audioForm(rec) })
}

/** Send one recording as the next audio of a blog article (the API transcribes it; the audio is never stored). */
export async function uploadArticleRecording(rec: PendingRecording): Promise<Article> {
  return api<Article>(`/articles/${rec.articleId}/recordings`, { method: 'POST', body: audioForm(rec) })
}
