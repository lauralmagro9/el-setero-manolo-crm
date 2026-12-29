import { ArrowLeft, LogOut, Moon, Sun } from 'lucide-react'
import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { supabase } from '@/lib/supabase'
import PageLoader from './PageLoader'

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

/** Shell of the entry screen and of the apps that are not the CRM (notes...): a slim top bar. */
export default function PortalLayout() {
  const { session } = useAuth()
  const atHome = useLocation().pathname === '/'
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex items-center justify-between border-b border-border bg-card px-4 py-2">
        <div className="flex items-center gap-3">
          {!atHome && (
            <Link to="/" aria-label="Volver al inicio" className="rounded-lg p-2 hover:bg-primary-soft">
              <ArrowLeft className="size-5" />
            </Link>
          )}
          <img src="/logo.png" alt="El Setero" className="h-10" />
        </div>
        <div className="flex items-center">
          <span className="mr-2 hidden truncate text-xs text-muted sm:block" title={session?.user.email}>{session?.user.email}</span>
          <ThemeToggle />
          <button onClick={() => supabase.auth.signOut()} aria-label="Cerrar sesión" className="rounded-lg p-2 hover:bg-primary-soft">
            <LogOut className="size-5" />
          </button>
        </div>
      </header>
      <main className="mx-auto w-full max-w-4xl flex-1 p-4 md:p-8">
        <PageLoader><Outlet /></PageLoader>
      </main>
    </div>
  )
}
