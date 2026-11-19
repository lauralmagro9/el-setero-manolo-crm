import { NavLink } from 'react-router-dom'
import { cn } from '@/lib/utils'

/** Tabs that switch between the pages of one section (Notas: hoy / antiguas; Blog: borradores / publicados). */
export default function SectionTabs({ tabs }: { tabs: { to: string; label: string }[] }) {
  return (
    <nav className="mb-4 flex gap-1 border-b border-border" aria-label="Secciones">
      {tabs.map((t) => (
        <NavLink
          key={t.to} to={t.to} end
          className={({ isActive }) => cn(
            '-mb-px border-b-2 px-4 py-2.5 text-sm font-semibold transition-colors',
            isActive ? 'border-primary text-foreground' : 'border-transparent text-muted hover:text-foreground',
          )}
        >
          {t.label}
        </NavLink>
      ))}
    </nav>
  )
}
