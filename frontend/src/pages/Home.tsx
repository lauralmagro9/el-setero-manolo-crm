import { Newspaper, NotebookPen, Users, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/ui'
import { cn } from '@/lib/utils'

const APPS: { to?: string; title: string; description: string; icon: LucideIcon }[] = [
  { to: '/crm', title: 'CRM', description: 'Empresas, pedidos, facturas y notas de clientes.', icon: Users },
  { to: '/notas', title: 'Notas', description: 'Graba ideas con la voz; cada día se pulen y se ordenan.', icon: NotebookPen },
  { to: '/blog', title: 'Blog', description: 'Graba un artículo del blog; se redacta y llega a WordPress para revisarlo.', icon: Newspaper },
]

/** Entry screen: one card per app (CRM, voice notes, article publisher). */
export default function HomePage() {
  return (
    <>
      <PageHeader title="¿Qué quieres hacer?" />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {APPS.map(({ to, title, description, icon: Icon }) => {
          const body = (
            <>
              <Icon className="size-8 text-primary" />
              <h2 className="text-lg font-bold">{title}</h2>
              <p className="text-sm text-muted">{description}</p>
            </>
          )
          const style = 'flex min-h-40 flex-col gap-2 rounded-xl border border-border bg-card p-5'
          return to ? (
            <Link key={title} to={to} className={cn(style, 'hover:bg-primary-soft')}>{body}</Link>
          ) : (
            <div key={title} aria-disabled="true" className={cn(style, 'opacity-60')}>{body}</div>
          )
        })}
      </div>
    </>
  )
}
