import { useParams } from 'react-router-dom'
import ArticleCapture from '@/components/ArticleCapture'

/** One existing blog article (draft, finished or published), opened from the Borradores or Publicados lists. */
export default function ArticleEditorPage() {
  const { id } = useParams()
  return <ArticleCapture key={id} articleId={id} />
}
