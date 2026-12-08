import { ArrowLeft, BarChart3, Bell, Building2, ClipboardList, ContactRound, FileText, Package, KanbanSquare, LayoutDashboard, LogOut, MessageSquare, Mic, Moon, Sun } from 'lucide-react'
import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { useUnreadAlertCount } from '@/lib/hooks'
import { supabase } from '@/lib/supabase'
import { cn } from '@/lib/utils'

const NAV: { to: string; label: string; icon: typeof FileText; end?: boolean }[] = [
  { to: '/crm', label: 'Inicio', icon: LayoutDashboard, end: true },
  { to: '/crm/empresas', label: 'Empresas', icon: Building2 },
  { to: '/crm/pipeline', label: 'Pipeline', icon: KanbanSquare },
  { to: '/crm/contactos', label: 'Contactos', icon: ContactRound },
  { to: '/crm/interacciones', label: 'Notas', icon: MessageSquare },
  { to: '/crm/pedidos', label: 'Pedidos', icon: ClipboardList },
  { to: '/crm/facturas', label: 'Facturas', icon: FileText, end: true },
  { to: '/crm/analisis', label: 'Análisis', icon: BarChart3 },
  { to: '/crm/productos', label: 'Productos', icon: Package },
]

function ThemeToggle() {
  const [dark, setDark] = useState(document.documentElement.classList.contains('dark'))
  const toggle = () => {
    const next = !dark
    document.documentElement.classList.toggle('dark', next)
    try { localStorage.setItem('theme', next ? 'dark' : 'light') } catch { /* private mode */ }
    setDark(next)
  }
  return (
    <button onClick={toggle} aria-label="Cambiar tema" className="rounded-lg p-2 hover:bg-primary-soft">
      {dark ? <Sun className="size-5" /> : <Moon className="size-5" />}
    </button>
  )
}

/** Bell with the number of unread alerts; it leads to the alerts page. */
function AlertBell() {
  const { data } = useUnreadAlertCount()
  const unread = data?.unread ?? 0
  return (
    <NavLink to="/crm/alertas" aria-label={`Alertas sin leer: ${unread}`} className="relative rounded-lg p-2 hover:bg-primary-soft">
      <Bell className="size-5" />
      {unread > 0 && (
        <span className="absolute -top-0.5 -right-0.5 flex min-w-5 items-center justify-center rounded-full bg-danger px-1 text-[11px] font-bold text-white">
          {unread > 99 ? '99+' : unread}
        </span>
      )}
    </NavLink>
  )
}

/** Shell of every logged-in screen: sidebar (desktop), bottom bar (phone) and the "Grabar" button. */
export default function Layout() {
  const { session } = useAuth()
  const navigate = useNavigate()
  const recording = useLocation().pathname === '/crm/grabar'

  return (
    <div className="flex min-h-dvh">
      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col border-r border-border bg-card p-4 md:flex">
        <Link to="/" className="mb-2 flex items-center gap-1 text-sm text-muted hover:underline">
          <ArrowLeft className="size-4" /> Todas las apps
        </Link>
        <img src="/logo.png" alt="El Setero" className="mx-auto mb-4 w-32" />
        <button
          onClick={() => navigate('/crm/grabar')}
          className="mb-4 flex items-center justify-center gap-2 rounded-lg bg-accent py-3 font-semibold text-accent-foreground hover:bg-accent-strong"
        >
          <Mic className="size-5" /> Grabar nota
        </button>
        <nav className="flex flex-1 flex-col gap-1">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to} to={to} end={end}
              className={({ isActive }) =>
                cn('flex items-center gap-3 rounded-lg px-3 py-2.5 font-medium hover:bg-primary-soft',
                  isActive && 'bg-primary text-primary-foreground hover:bg-primary')}
            >
              <Icon className="size-5" /> {label}
            </NavLink>
          ))}
        </nav>
        <div className="flex items-center justify-between border-t border-border pt-3">
          <span className="truncate text-xs text-muted" title={session?.user.email}>{session?.user.email}</span>
          <div className="flex">
            <AlertBell />
            <ThemeToggle />
            <button onClick={() => supabase.auth.signOut()} aria-label="Cerrar sesión" className="rounded-lg p-2 hover:bg-primary-soft">
              <LogOut className="size-5" />
            </button>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-border bg-card px-4 py-2 md:hidden">
          <div className="flex items-center gap-1">
            <Link to="/" aria-label="Todas las apps" className="rounded-lg p-2 hover:bg-primary-soft"><ArrowLeft className="size-5" /></Link>
            <img src="/logo.png" alt="El Setero" className="h-10" />
          </div>
          <div className="flex">
            <AlertBell />
            <ThemeToggle />
            <button onClick={() => supabase.auth.signOut()} aria-label="Cerrar sesión" className="rounded-lg p-2 hover:bg-primary-soft">
              <LogOut className="size-5" />
            </button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 p-4 pb-28 md:p-8 md:pb-8">
          <Outlet />
        </main>
      </div>

      {!recording && (
        <button
          onClick={() => navigate('/crm/grabar')}
          aria-label="Grabar nota de voz"
          className="fixed right-4 bottom-20 z-40 flex size-14 items-center justify-center rounded-full bg-accent text-accent-foreground shadow-lg hover:bg-accent-strong md:hidden"
        >
          <Mic className="size-6" />
        </button>
      )}

      <nav className="fixed inset-x-0 bottom-0 z-30 flex overflow-x-auto border-t border-border bg-card pb-[env(safe-area-inset-bottom)] md:hidden">
        {NAV.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to} to={to} end={end}
            className={({ isActive }) =>
              cn('flex min-w-[4.5rem] flex-1 shrink-0 flex-col items-center gap-0.5 py-2 text-[11px] font-medium', isActive ? 'text-primary' : 'text-muted')}
          >
            <Icon className="size-5" /> {label}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}
