import { Component, Suspense, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { Button, Card, Spinner } from './ui'

/** Shows a way out when a screen fails (e.g. it could not be downloaded); another address tries again. */
class PageBoundary extends Component<{ path: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidUpdate(previous: { path: string }) {
    if (this.state.failed && previous.path !== this.props.path) this.setState({ failed: false })
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <Card className="flex flex-col items-start gap-3">
        <p>No se ha podido abrir esta pantalla. Comprueba la conexión y vuelve a intentarlo.</p>
        <Button onClick={() => window.location.reload()}>Reintentar</Button>
      </Card>
    )
  }
}

/** The screen of the current address: each one is downloaded the first time it is opened. */
export default function PageLoader({ children }: { children: ReactNode }) {
  return (
    <PageBoundary path={useLocation().pathname}>
      <Suspense fallback={<Spinner />}>{children}</Suspense>
    </PageBoundary>
  )
}
