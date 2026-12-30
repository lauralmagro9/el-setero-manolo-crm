import {
  ArrowLeft, BarChart3, Bell, Building2, ClipboardList, ContactRound, FileText, KanbanSquare, LayoutDashboard, LogOut, Menu,
  MessageSquare, Mic, Moon, Package, Search, Sun, Truck, Wallet,
} from 'lucide-react'
import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { useUnreadAlertCount } from '@/lib/hooks'
import { supabase } from '@/lib/supabase'
import { cn } from '@/lib/utils'
import GlobalSearch from './GlobalSearch'
import PageLoader from './PageLoader'
import { Modal } from './ui'

interface NavItem { to: string; label: string; icon: typeof FileText; end?: boolean }

const NAV: NavItem[] = [
  { to: '/crm', label: 'Hoy', icon: LayoutDashboard, end: true },
  { to: '/crm/empresas', label: 'Empresas', icon: Building2 },
  { to: '/crm/pipeline', label: 'Pipeline', icon: KanbanSquare },
  { to: '/crm/contactos', label: 'Contactos', icon: ContactRound },
  { to: '/crm/interacciones', label: 'Notas', icon: MessageSquare },
  { to: '/crm/pedidos', label: 'Pedidos', icon: ClipboardList },
  { to: '/crm/facturas', label: 'Facturas', icon: FileText, end: true },
  { to: '/crm/analisis', label: 'Análisis', icon: BarChart3 },
  { to: '/crm/productos', label: 'Productos', icon: Package },
]

/** The bottom bar of the phone has room for these; the rest are under "Más". */
const PHONE_MAIN = ['/crm', '/crm/pedidos', '/crm/empresas', '/crm/facturas']
const PHONE_BAR = PHONE_MAIN.map((to) => NAV.find((n) => n.to === to)!)
const PHONE_MORE: NavItem[] = [
  ...NAV.filter((n) => !PHONE_MAIN.includes(n.to)),
  { to: '/crm/cobros', label: 'Cobros', icon: Wallet },
  { to: '/crm/facturas/hojas-entrega', label: 'Hojas de entrega', icon: Truck },
  { to: '/crm/alertas', label: 'Alertas', icon: Bell },
]

const phoneTab = (active: boolean) =>
  cn('flex min-w-0 flex-1 flex-col items-center gap-0.5 py-2 text-[11px] font-medium', active ? 'text-primary' : 'text-muted')

/** Bottom bar of the phone: the four everyday screens and "Más" with the others. */
function PhoneNav() {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  const inMore = PHONE_MORE.some((n) => pathname === n.to || pathname.startsWith(`${n.to}/`))
  // "Facturas" also covers its documents, but not the delivery notes, which are under "Más"
  const active = ({ to }: NavItem) => (to === '/crm' ? pathname === to : !inMore && (pathname === to || pathname.startsWith(`${to}/`)))
  return (
    <nav className="fixed inset-x-0 bottom-0 z-30 flex border-t border-border bg-card pb-[env(safe-area-inset-bottom)] md:hidden">
      {PHONE_BAR.map((item) => (
        <Link key={item.to} to={item.to} aria-current={active(item) ? 'page' : undefined} className={phoneTab(active(item))}>
          <item.icon className="size-5" /> {item.label}
        </Link>
      ))}
      <button type="button" aria-haspopup="dialog" onClick={() => setOpen(true)} className={phoneTab(inMore)}>
        <Menu className="size-5" /> Más
      </button>
      {open && (
        <Modal title="Más" onClose={() => setOpen(false)}>
          <div className="grid grid-cols-2 gap-2">
            {PHONE_MORE.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} onClick={() => setOpen(false)} className={({ isActive }) =>
                cn('flex min-h-14 items-center gap-3 rounded-lg border border-border px-3 text-sm font-medium', isActive ? 'bg-primary text-primary-foreground' : 'bg-card')}>
                <Icon className="size-5 shrink-0" /> {label}
              </NavLink>
            ))}
          </div>
        </Modal>
      )}
    </nav>
  )
}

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
  const [searching, setSearching] = useState(false)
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
        <button type="button" onClick={() => setSearching(true)} className="mb-4 flex min-h-11 items-center gap-2 rounded-lg border border-border px-3 text-sm text-muted hover:bg-primary-soft">
          <Search className="size-4" /> <span className="flex-1 text-left">Buscar</span> <kbd className="text-xs">Ctrl K</kbd>
        </button>
        <nav className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to} to={to} end={end}
              className={({ isActive }) =>
                cn('flex items-center gap-3 rounded-lg px-3 py-2 font-medium hover:bg-primary-soft',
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

      {/* On phones nothing may be wider than the screen: the browser would enlarge the page and leave the bottom bar out of view */}
      <div className="flex min-w-0 flex-1 flex-col max-md:overflow-x-clip">
        <header className="flex items-center justify-between border-b border-border bg-card px-4 py-2 md:hidden">
          <div className="flex items-center gap-1">
            <Link to="/" aria-label="Todas las apps" className="rounded-lg p-2 hover:bg-primary-soft"><ArrowLeft className="size-5" /></Link>
            <img src="/logo.png" alt="El Setero" className="h-10" />
          </div>
          <div className="flex">
            <button type="button" onClick={() => setSearching(true)} aria-label="Buscar" className="rounded-lg p-2 hover:bg-primary-soft"><Search className="size-5" /></button>
            <AlertBell />
            <ThemeToggle />
            <button onClick={() => supabase.auth.signOut()} aria-label="Cerrar sesión" className="rounded-lg p-2 hover:bg-primary-soft">
              <LogOut className="size-5" />
            </button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 p-4 pb-28 md:p-8 md:pb-8">
          <PageLoader><Outlet /></PageLoader>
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

      <PhoneNav />
      <GlobalSearch open={searching} setOpen={setSearching} />
    </div>
  )
}
