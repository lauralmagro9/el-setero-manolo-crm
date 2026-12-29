import { lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import PortalLayout from './components/PortalLayout'
import { Spinner } from './components/ui'
import { useAuth } from './lib/auth'
import LoginPage from './pages/Login'

// Each screen is downloaded when it is opened
const AlertsPage = lazy(() => import('./pages/Alerts'))
const ArticleEditorPage = lazy(() => import('./pages/ArticleEditor'))
const CompanyDetailPage = lazy(() => import('./pages/CompanyDetail'))
const CompaniesPage = lazy(() => import('./pages/Companies'))
const ContactDetailPage = lazy(() => import('./pages/ContactDetail'))
const ContactsPage = lazy(() => import('./pages/Contacts'))
const DashboardPage = lazy(() => import('./pages/Dashboard'))
const DraftArticlesPage = lazy(() => import('./pages/DraftArticles'))
const HomePage = lazy(() => import('./pages/Home'))
const InteractionDetailPage = lazy(() => import('./pages/InteractionDetail'))
const InteractionsPage = lazy(() => import('./pages/Interactions'))
const InvoicesPage = lazy(() => import('./pages/Invoices'))
const NewInvoicePage = lazy(() => import('./pages/NewInvoice'))
const InvoiceDetailPage = lazy(() => import('./pages/InvoiceDetail'))
const DeliveryNotesPage = lazy(() => import('./pages/DeliveryNotes'))
const DeliveryNotePage = lazy(() => import('./pages/DeliveryNotes').then((page) => ({ default: page.DeliveryNotePage })))
const ReceivablesPage = lazy(() => import('./pages/Receivables'))
const AnalyticsPage = lazy(() => import('./pages/Analytics'))
const NewArticlePage = lazy(() => import('./pages/NewArticle'))
const NotesPage = lazy(() => import('./pages/Notes'))
const OldNotesPage = lazy(() => import('./pages/OldNotes'))
const PublishedArticlesPage = lazy(() => import('./pages/PublishedArticles'))
const OrderDetailPage = lazy(() => import('./pages/OrderDetail'))
const OrdersPage = lazy(() => import('./pages/Orders'))
const PipelinePage = lazy(() => import('./pages/Pipeline'))
const ProductsPage = lazy(() => import('./pages/Products'))
const RecordPage = lazy(() => import('./pages/Record'))

export default function App() {
  const { session, loading } = useAuth()
  if (loading) return <Spinner />
  if (!session) return <LoginPage />
  return (
    <Routes>
      <Route element={<PortalLayout />}>
        <Route index element={<HomePage />} />
        <Route path="notas" element={<NotesPage />} />
        <Route path="notas/antiguas" element={<OldNotesPage />} />
        <Route path="blog" element={<NewArticlePage />} />
        <Route path="blog/borradores" element={<DraftArticlesPage />} />
        <Route path="blog/publicados" element={<PublishedArticlesPage />} />
        <Route path="blog/:id" element={<ArticleEditorPage />} />
        <Route path="publicador/*" element={<Navigate to="/blog" replace />} />
      </Route>
      <Route path="crm" element={<Layout />}>
        <Route index element={<DashboardPage />} />
        <Route path="empresas" element={<CompaniesPage />} />
        <Route path="empresas/:id" element={<CompanyDetailPage />} />
        <Route path="pipeline" element={<PipelinePage />} />
        <Route path="contactos" element={<ContactsPage />} />
        <Route path="contactos/:id" element={<ContactDetailPage />} />
        <Route path="interacciones" element={<InteractionsPage />} />
        <Route path="interacciones/:id" element={<InteractionDetailPage />} />
        <Route path="facturas" element={<InvoicesPage />} />
        <Route path="facturas/nueva" element={<NewInvoicePage />} />
        <Route path="facturas/hojas-entrega" element={<DeliveryNotesPage />} />
        <Route path="facturas/hojas-entrega/:id" element={<DeliveryNotePage />} />
        <Route path="facturas/:id" element={<InvoiceDetailPage />} />
        <Route path="cobros" element={<ReceivablesPage />} />
        <Route path="analisis" element={<AnalyticsPage />} />
        <Route path="pedidos" element={<OrdersPage />} />
        <Route path="pedidos/:id" element={<OrderDetailPage />} />
        <Route path="alertas" element={<AlertsPage />} />
        <Route path="productos" element={<ProductsPage />} />
        <Route path="grabar" element={<RecordPage />} />
        <Route path="*" element={<Navigate to="/crm" replace />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
