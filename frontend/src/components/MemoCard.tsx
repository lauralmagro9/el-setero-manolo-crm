import DeleteButton from '@/components/DeleteButton'
import { Badge, Card } from '@/components/ui'
import type { VoiceMemo } from '@/lib/types'
import { formatDateTime } from '@/lib/utils'

/** One voice note with its date, its processing status and (while pending) a delete button. */
export default function MemoCard({ memo }: { memo: VoiceMemo }) {
  const pending = memo.export_status === 'pendiente'
  return (
    <Card className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2 text-xs text-muted">
        <span>{formatDateTime(memo.recorded_at)}</span>
        <Badge tone={pending ? 'yellow' : 'green'}>{pending ? 'Pendiente de procesar' : 'Enviada al panel'}</Badge>
      </div>
      <p className="whitespace-pre-wrap text-sm">{memo.transcript}</p>
      {pending && (
        <div className="self-end">
          <DeleteButton iconOnly path={`/voice-memos/${memo.id}`} label="Borrar nota"
            confirmText="¿Borrar esta nota? No llegará al panel de notas." />
        </div>
      )}
    </Card>
  )
}
