import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import PortalLayout from './components/PortalLayout'
import { Spinner } from './components/ui'
import { useAuth } from './lib/auth'
import AlertsPage from './pages/Alerts'
import ArticleEditorPage from './pages/ArticleEditor'
import CompanyDetailPage from './pages/CompanyDetail'
import CompaniesPage from './pages/Companies'
import ContactDetailPage from './pages/ContactDetail'
import ContactsPage from './pages/Contacts'
import DashboardPage from './pages/Dashboard'
import DraftArticlesPage from './pages/DraftArticles'
import HomePage from './pages/Home'
import InteractionDetailPage from '@/pages/InteractionDetail'
import InteractionsPage from './pages/Interactions'
import InvoicesPage from './pages/Invoices'
import NewInvoicePage from './pages/NewInvoice'
import InvoiceDetailPage from './pages/InvoiceDetail'
import DeliveryNotesPage, { DeliveryNotePage } from './pages/DeliveryNotes'
import ReceivablesPage from './pages/Receivables'
import AnalyticsPage from './pages/Analytics'
import LoginPage from './pages/Login'
import NewArticlePage from './pages/NewArticle'
import NotesPage from './pages/Notes'
import OldNotesPage from './pages/OldNotes'
import PublishedArticlesPage from './pages/PublishedArticles'
import OrderDetailPage from '@/pages/OrderDetail'
import OrdersPage from './pages/Orders'
import PipelinePage from './pages/Pipeline'
import ProductsPage from './pages/Products'
import RecordPage from './pages/Record'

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
