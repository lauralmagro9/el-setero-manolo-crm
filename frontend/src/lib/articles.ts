import type { Article, ArticleStatus } from './types'

/** How each article status is shown: its label and the colour of its badge. */
export const ARTICLE_STATUS: Record<ArticleStatus, { label: string; tone: 'yellow' | 'neutral' | 'green' }> = {
  borrador: { label: 'Borrador', tone: 'yellow' },
  terminado: { label: 'Terminado: se redactará en la próxima tarea', tone: 'neutral' },
  publicado: { label: 'Enviado a WordPress', tone: 'green' },
}

/** First words of the article's first recording, to recognise it in a list. */
export function articlePreview(article: Article, maxLength = 160): string {
  const text = article.recordings[0]?.transcript
  if (!text) return article.has_image ? 'Solo tiene foto, todavía sin grabaciones.' : 'Todavía sin grabaciones.'
  return text.length > maxLength ? `${text.slice(0, maxLength)}…` : text
}
