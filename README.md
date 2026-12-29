# El Setero Manolo CRM

Central database and API of the business.

- **Database**: Postgres. Development runs on Supabase local (Docker); production on Supabase cloud. Alembic owns the `public` schema.
- **Auth**: Supabase Auth (email + password, public sign-up disabled). The API validates the Supabase JWT on every `/api` call.
- **API**: FastAPI (`/api/...`, docs at `/docs`). Business logic lives in `services/` so future agents reuse it.
- **Voice notes**: audio is transcribed with Groq (Whisper Large V3 Turbo) and only the transcript is stored (as a *pending* interaction).

## Development

Requirements: Docker Desktop, Node (for `npx supabase`) and Poetry.

```bash
npx supabase start
```

Copy `.env.example` to `.env` (the defaults match Supabase local) and set `TRANSCRIPTION_API_KEY` (and `AGENTS_API_KEY` for the order agent). Then:

```bash
poetry install
poetry run alembic upgrade head
poetry run uvicorn --factory el_setero_manolo_app.crm.api.app:create_app --reload
```

Tests **empty the database in `DATABASE_URL`**, so point it at a throw-away one for that command (PowerShell; the variable lasts for the session, so remove it afterwards):

```powershell
$env:DATABASE_URL = "<your DATABASE_URL with /setero_pytest as database name>"
poetry run pytest
Remove-Item Env:DATABASE_URL
```

Frontend (React + Vite, Spanish UI) in `frontend/`:

```bash
cd frontend
npm install
cp .env.example .env.local   # fill VITE_SUPABASE_ANON_KEY from `npx supabase status`
npm run dev                  # https://localhost:5173 (self-signed; VITE_HTTPS=false for plain HTTP)
npm run build
```

To test the microphone from a phone on the LAN, open `https://<your-pc-ip>:5173` (HTTPS is required).

| Service | URL |
|---|---|
| Frontend (dev) | https://localhost:5173 |
| API / docs | http://localhost:8000 · http://localhost:8000/docs |
| Supabase Studio (create users, edit orders/stock/invoices) | http://localhost:54323 |
| Postgres | 127.0.0.1:54322 |

Create users in Studio → Authentication → Users (sign-up is disabled).

## End-to-end environment

```bash
poetry run pytest -m e2e
```

Independent of the rest of the tests (a plain `pytest` skips it). It runs `alembic upgrade head`, **empties every table of `public` except `alembic_version`** in `DATABASE_URL` (the Supabase credentials in the `auth` schema are not touched), loads the seed data (`tests/utils/seed.py`), builds the frontend and deploys everything on **http://127.0.0.1:8010**. The app **stays running after the tests** (detached; output in `.e2e/server.log`) with the seeded data, so you can log in and use it; the next e2e run replaces it. To stop it by hand, kill the pid in `.e2e/server.pid`. It refuses to run if the database host is not in `[e2e] allowed_database_hosts` (`settings.toml`).

## CRM screens

Lists are tables on a computer and cards on a phone. The phone's bottom bar has the four everyday screens and **Más** with the rest. **Buscar** (Ctrl+K) searches companies, contacts, invoices and notes at once.

- **Hoy** (`/crm`): what needs attention: deliveries late, for today and for tomorrow (**Entregado** marks them), overdue payments (**Cobrar**), questions of the notes agent, orders to complete and tasks. Below, the sales overview (`GET /api/dashboard/sales`). Orders "Entregado" of the week (from Monday) and of the month, dated by their delivery date (the request date when they have none) and valued at their agreed prices; the amount still to collect from issued invoices; and the orders not yet delivered. Lines without price add nothing and are reported.
- **Empresas**: shows each company's primary contact. A company's page gathers its orders (**Nuevo pedido** starts one for it), its documents and what it owes (**Nueva factura**, **Cobrar**). Receipts to an individual count for the company of their order or contact (`GET /api/invoices?company_id=…`, `GET /api/invoices/receivables?company_id=…`).
- **Contactos**: three sections (companies, private customers, suppliers). Customer and supplier status are edited on the contact. With a company, they are shared by the company and all its contacts (changing the company, e.g. in Pipeline, updates them too). A contact's page lists their orders and interactions.
- **Notas** (interactions): an interaction belongs to a company, a contact or both; it counts as unassigned only when it has neither. A voice note can be recorded for a private contact. **Editar** changes any interaction, the transcript of a voice note included; the notes agent does not read again one it has already processed. Tasks are edited too (title, details and date: `PATCH /api/tasks/{id}`).
- **Pedidos**: orders can be created by hand (**Nuevo pedido**), for a company or a private customer. Each line keeps its agreed price (what the customer pays; for truffle, without VAT), editable in the order; the table shows prices and totals, and the status is changed from a dropdown. Every status has its own colour (`frontend/src/components/orderTone.ts`), and the list is filtered by several statuses at once, company, product and range of delivery dates (`GET /api/orders?status=…&status=…&company_id=…&product_id=…&delivery_from=…&delivery_to=…`). **Crear factura** makes the invoice or, for truffle, the delivery note of an order that has neither yet. A delivery note made without its order is linked to it later with **Ligar a un pedido** in *Hojas de entrega* (`PUT /api/delivery-notes/{id}/order`: same company, some product in common and the agreed price). **Repetir** opens a new order with the customer, products, quantities and prices of an earlier one. The order form shows the last price agreed with the customer for each product (`GET /api/orders/last-prices`; cancelled orders do not count). The bin deletes an order with its tasks and alerts (`DELETE /api/orders/{id}`, soft delete); it is refused (409) while the order has an invoice in force or a delivery note.
- **Facturas**: the list shows the total of each document and is filtered by payment (pending, overdue, paid) and issue date (`GET /api/invoices?payment=…&issued_from=…&issued_to=…`); the filters stay in the address. *Cobros pendientes* opens each document and records its payments. The customer links to the company or the contact. Payment and sending status are dropdowns. The page of an invoice also marks it as paid or pending and shows and corrects the payment method (`PATCH /api/invoices/{id}/payments/{payment_id}`).
- One order, note or delivery note has its own page (`/crm/pedidos/{id}`, `/crm/interacciones/{id}`, `/crm/facturas/hojas-entrega/{id}`): alerts and related records link straight to it.
- **Análisis**: sales, days to collect, conversion, and the kilos sold and on order by product, by customer and by both (`GET /api/analytics`). Sold: valid invoices, delivery notes not yet invoiced and delivered orders without document. On order: orders neither delivered nor documented, dated by their delivery date (the request date when they have none). Each kilo counts once and only lines in kg count.

## Speed

- Each screen is downloaded when it is first opened (`lazy` in `frontend/src/App.tsx`); the service worker then keeps them all on the device. Files under `/assets` have a hash in the name and are cached for good; a missing one is a 404 and the page reloads itself to get the new version (`main.tsx`).
- Search boxes wait until the user stops typing (`useDebounced`).
- Lists load what they show for the whole page at once, never record by record (`selectinload` in the `list_*` services, `invoices.to_out_list`). `tests/integration/crm/test_performance.py` fails if the queries grow with the records.

## Invoicing

Invoices are issued from Facturas → **Nueva factura** (a new order is created with them) or from an existing order with **Crear factura** (Pedidos). An invoice to a company belongs to a single one, and its customer data comes from the company's **billing data** (nombre fiscal, NIF/CIF fiscal and dirección fiscal), so a fruit shop run by a self-employed person is invoiced under the owner's name.

- Existing company: its billing data is copied into the invoice (edit them from the form if they are missing). New company: every company field is required, plus the billing data, and it is created together with the invoice in one transaction.
- The copy means editing the company later never changes an issued invoice.
- Dates: fecha de expedición and fecha de operación (both default to today). Number `VDA<year of the issue date>-<0001>`, one sequence per series and year. Truffle invoices are `L-<yy>-<0001>` (L-26-0001), also restarting every year.
- Lines: the product is mandatory (products can share their name with another species or description; every picker shows the three) and the documents print product, species and description; the form shows the totals live (calculated by the API). VAT comes from `[invoicing.vat_rates]` per series (fallback `[invoicing] vat_rate`). VDA is a receipt ("Recibo Venta Directa") with VAT 0: the form and the PDF show no VAT at all, only the total.
- The first screen of the form only chooses the receipt: "Recibo VDA" to a company or to an individual (`buyer_type` "particular": a ticket with no company or customer data), or "Recibo REAGP" (`reagp`, always to a company) with or without traceability (`traceability`, default true; without it no document or number is issued and lines may use any unit).
- A REAGP receipt is a "Recibo Recolector REAGP" that adds the flat-rate compensation and withholds IRPF on base + compensation (`[invoicing.reagp]`, 12 % and 2 % by default; the rates are copied into the invoice when issued). Its PDF carries the REAGP legend and a box for the holder's signature (blank to sign by hand, or the image in `[issuer] signature_file`). The receipt prints the holder's NIF (the sale code without `[issuer] sale_code_prefix`) and each company has its own series, `<letter>-<0001>` (A, B ... Z, AA, BB ...; letter assigned on its first receipt; the sequence never restarts). It needs every line in kg and comes with a traceability document without prices, numbered `VDA<year>-<0001>` from the same sequence as individual receipts (`GET /api/invoices/{id}/traceability`, emailed together with the receipt).
- An invoice issued on its own creates its order (status `[invoicing] order_status`, "Entregado"), shown on the company's and the contact's pages; deleting the invoice also deletes that order. A receipt to an individual can be associated with a contact (when issued or later, from Facturas); contacts without company are private customers.
- Invoicing an existing order (`order_id`) fills in its customer and lines. The customer must be the order's one, and an order is invoiced only once and not when cancelled. Each invoice line links to its order line (`order_item_id`): an agreed price is binding, and a line without price takes the invoiced one. That price is what the customer pays, so the base is worked out from it, except in the series of `[invoicing] base_price_types` (truffle): there the invoice or delivery note uses it as it is and the VAT is added on top. The order keeps its status, and deleting that invoice **keeps** the order.
- A delivery note can deliver an existing order (`order_id`, and `order_item_id` in its lines) under the same rules. That order cannot be invoiced on its own afterwards: the invoice of the note links to it instead of creating another order, and voiding that invoice keeps it.
- Payment state belongs to the invoice: every invoice starts pending. Choosing *Pagada* records a payment of what is outstanding (table `payment`); going back to *Pendiente de pago* deletes its payments.
- The page of an invoice also shows and changes whether it was sent, and shows its VAT. An issued invoice never changes its VAT in place: choosing another rate (`[invoicing.vat_correction] rates`) opens its rectification, by substitution (`vat_rate` in `POST /api/invoices/{id}/rectify`): the new document holds every line at the new rate and the original stops counting. Series without VAT cannot get one.
- Only the VDA series can be issued for now (`[invoicing] enabled_types`); Agrario and Empresa already exist in the model.
- Seller data (`ISSUER_NAME`, `ISSUER_TAX_ID`, `ISSUER_ADDRESS`; company receipts also need `ISSUER_HOME_ADDRESS`, printed instead of the farm address, with the place of operation from `[invoicing.reagp] operation_place`) and the logo (`assets/logo.png`) are printed on the PDF; without them no invoice can be issued.
- Email: set `EMAIL_ENABLED=true`, `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT`, `EMAIL_SMTP_SSL` (true for port 465), `EMAIL_SMTP_USERNAME`, `EMAIL_SMTP_PASSWORD`, `EMAIL_SENDER` and `EMAIL_INVOICE_RECIPIENT` in `.env`. Every invoice is sent to that configured address (the customer is not emailed; the invoice carries no email or phone). Status: `pending` (email disabled or not sent yet), `sent`, `failed` (the invoice is kept; choose *Enviar por correo ahora* in the sending dropdown to retry). Choosing *Enviada* there only records the state, without emailing. Hosting: Render's free web services block outbound traffic on ports 25, 465 and 587, so SMTP fails there (`Network is unreachable` or a timeout); use a paid instance type to send email. Until then keep `EMAIL_ENABLED=false`: nothing is sent and the option to email is disabled.

## Agents and alerts

Two agents (`el_setero_manolo_app/crm/services/agents/`, settings in `[agents]`) leave an `AgentExecution` row per run and write as `system`.

- **Order agent** (`order_agent.py`): after `POST /api/voice-notes` a background task reads the pending voice note with a Groq model (`[agents] model`, key `AGENTS_API_KEY`). The model only *extracts* the note into a validated JSON structure (`NoteExtraction`: customer, products, quantities, date; it is asked again up to `[agents] extraction_retries` times if the answer does not fit). Plain code then looks the customer and products up (`find_contact`, `find_product`) and decides. It never guesses a private customer from a name: when the user recorded the note for a contact without company, that contact is the customer (order or draft without company), unless the note names a known business, which leaves a draft to review. The order is created with `created_by_agent=true` and `source_interaction_id`. When anything is ambiguous (two contacts with the same name, unknown product or company, doubtful quantity) it creates no order: it saves an order draft with what is known and raises a `pedido_incompleto` alert for the user to complete; a note whose purpose cannot be understood raises `nota_en_revision`. A note left `procesando` by a dead process is freed after `[agents] processing_timeout_minutes`. A missing delivery date is not ambiguity: the order is created without it and a `pedido_sin_fecha_entrega` alert asks the user to fill it in. Without a key the note stays `pendiente`; retry with `POST /api/agents/process-pending` (button on the alerts page) or `python -m el_setero_manolo_app.crm.run_agents orders`. `Product.aliases` ("chantarelas" for "rebozuelos") are matched too.
- **Stock agent** (`stock_agent.py`, plain queries, no model): open orders vs. available stock, lots expiring within `[dashboard] expiry_alert_days` (with the customers who bought that product or are interested) and low stock. A model only words the alert text (`[agents.stock] use_llm_for_text`). One alert per type + entity + day (`dedupe_key`). Run it with `POST /api/agents/run-stock` or from a daily cron: `python -m el_setero_manolo_app.crm.run_agents stock`.
- Alerts: `GET /api/alerts`, `POST /api/alerts/{id}/read`; the bell in the menu counts the unread ones and the alerts page (`/crm/alertas`) lists them.

## Audit columns and soft delete

Every table inherits these columns from `Base` (`models.py`), so a new table gets them without writing anything: `created_at`, `modified_at`, `created_by` (all NOT NULL), and `deleted_at` / `deleted_by`.

- `created_by` is the logged-in user's email (the API binds it per request in `api/auth.py::bind_actor`); scripts, agents and the seed are recorded as `system` (`[audit] default_actor`). Code that inserts with raw SQL must fill the three columns itself (see `services/invoices.py::_next_number`).
- **Deleting never removes rows.** `services/deletion.py::delete_record(session, Model, id)` sets `deleted_at` / `deleted_by`; from then on the row is invisible to every ORM query and to the SQL views. `execution_options(include_deleted=True)` shows deleted rows; to restore one, set its `deleted_at` back to NULL.
- What happens to related records is declared in `DELETE_RULES`: *cascade* (a company takes its contacts, interactions and orders with it), *detach* (deleting a contact keeps its interactions, without contact) or *block* (a company with invoices, or a product used by lots or orders, cannot be deleted: the API answers 409 with the reason).
- Uniqueness (company NIF, product name + species + description, lot code, interaction external id) only counts live rows, so a deleted name or NIF can be reused. Invoice numbers stay unique forever: a deleted invoice leaves a gap in the numbering.
- New views must filter `deleted_at IS NULL` (see `views.py`).

## Security

Only the backend may read or write data. The frontend uses Supabase just to log in.

- `security.secure_public_schema` enables Row Level Security on every table of `public` and revokes the `anon`/`authenticated` grants (this also protects the SQL views). It runs in the migration `secure_public_schema`.
- **Every migration that creates tables or views must end by calling `secure_public_schema(op.get_bind())`.** `tests/security/test_security.py` fails if a table is left open.
- Local: the Supabase Data API is disabled in `supabase/config.toml` (`[api] enabled = false`).
- Cloud: disable it too (Project Settings -> Data API) and keep `DATABASE_URL` (the pooler URL) and the Groq key only in the hosting provider's environment variables.
- Running `pytest` empties the database in `DATABASE_URL` (see Development): never run it against data you want to keep.

## Voice memos (notes outside the CRM)

The app opens on an entry screen (`/`) with three doors: CRM (`/crm/*`), Notes (`/notas`) and the blog (`/blog`, see below). A voice memo is **not** a CRM interaction: it is transcribed on upload and kept in its own table, `workspace.voice_memo` (schema `[workspace] schema`; everything outside the CRM goes in this schema, closed to the Supabase API roles by `secure_workspace_schema`).

Daily processing, without giving Claude access to the database (scheduled task `notas-de-voz-diarias`, 08:30):

1. `python -m el_setero_manolo_app.notas.export_memos pull` logs in to Supabase as `SUPABASE_USERNAME` / `SUPABASE_PASSWORD` (with `SUPABASE_ANON_KEY`), reads the pending memos through the API (`[memo_export] api_url`) and writes `memos-inbox/YYYY-MM-DD.json`.
2. Claude reads that file, polishes each memo (title, tidy text, key ideas) and writes the notes into the `notes` collection of the dashboard artifact.
3. `python -m el_setero_manolo_app.notas.export_memos ack <file>` marks the memos as exported and moves the file to `memos-inbox/done/`. If publishing fails, nothing is acknowledged and the memos are picked up again next day.

## Blog articles (publisher)

The owner records a blog article in the app (`/blog` opens straight on the recording screen; **Borradores** and **Publicados** are separate pages, the latter a table filterable by date and text; the old `/publicador` URL redirects there): one or several audios, each transcribed with Groq when it is added (the audio is never kept), plus an optional photo chosen from the gallery or taken with the camera, before or after recording. When he presses **Terminar** the article becomes `terminado`; a draft can also be reopened. Tables `workspace.article` and `workspace.article_recording`; the photo is kept in the database only until the article reaches WordPress.

Daily processing (scheduled task `articulos-blog-diarios`), again without giving Claude any credentials:

1. `python -m el_setero_manolo_app.blog.export_articles --env-file el_setero_manolo_app/blog/.env.articles pull` writes `articles-inbox/YYYY-MM-DD.json`: the transcripts of every finished article, the blog's categories and its published posts (for internal links).
2. Claude reads that file and `el_setero_manolo_app/blog/ARTICLE_STYLE.md` (the author's-voice rules from the old ArticleGenerator) and writes `articles-inbox/YYYY-MM-DD.out.json` with `id`, `title`, `content` (HTML), `metadescription` and `category` per article.
3. `python -m el_setero_manolo_app.blog.export_articles --env-file el_setero_manolo_app/blog/.env.articles publish articles-inbox/YYYY-MM-DD.json` uploads the photo, creates the post in WordPress as **pending review** (`[wordpress] post_status`) and marks the article `publicado` in the API. An article that fails stays `terminado` and is retried the next day (a post that was created but could not be reported is remembered in `articles-inbox/posted.json`, so it is never created twice).

Short articles are merged rather than published thin. When an article has little content (under `[article_export] min_words` words of transcript, or only one loose fact), Claude looks for a published post on the same subject (`export_articles fetch-post <post id>` writes its full text to `articles-inbox/posts/`). If one fits, it writes the merged text to `articles-inbox/merges/<article id>.json`, lists the article under `held` in the `.out.json` and does not publish it. `publish` records it in `articles-inbox/held.json` and later pulls skip it. The owner approves or rejects the proposal in the task's run session:

- approved: `export_articles merge <article id>` rewrites the published post in place (it stays published and keeps its URL; the old text stays under WordPress Revisions) and marks the article `publicado` with that post's id and link. If the article has a photo, `merge` uploads it and puts it as an image block where Claude wrote `<!-- foto-nueva -->` (at the end when the mark is missing), with the `photo_alt` description; the post's featured image is not changed;
- rejected: `export_articles release <article id>` hands the article to the next pull flagged `standalone`, and it is published on its own.

Production credentials (Supabase login, `ARTICLE_EXPORT_API_URL`, `WORDPRESS_USER` / `WORDPRESS_PASSWORD`, an Application Password) go in `el_setero_manolo_app/blog/.env.articles` (copy `.env.articles.example`; git-ignored). It replaces the old `ArticleGenerator` (Google Drive + Gemini + Google Docs), which is no longer needed.

### Test credentials vs. production

The task never reads `.env` (local). It always uses **`el_setero_manolo_app/notas/.env.memos`**, which points at production, so the local database and the real one are never mixed:

| Use | Credentials | Command |
|---|---|---|
| Testing the feature | A test user of Supabase local, in `.env` (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_USERNAME`, `SUPABASE_PASSWORD`, `MEMO_EXPORT_API_URL`; see `.env.example`) | `python -m el_setero_manolo_app.notas.export_memos pull` |
| Scheduled task (real notes) | Production, in `el_setero_manolo_app/notas/.env.memos` (copy `el_setero_manolo_app/notas/.env.memos.example`; git-ignored) | `python -m el_setero_manolo_app.notas.export_memos --env-file el_setero_manolo_app/notas/.env.memos pull` |

With `--env-file`, only that file (plus process environment variables) overrides `settings.toml`; `.env` is ignored. If `el_setero_manolo_app/notas/.env.memos` is missing, the task stops with an error instead of falling back to local.

## Layout

- `el_setero_manolo_app/models.py`: tables (SQLAlchemy 2). Only real data is stored.
- `el_setero_manolo_app/crm/views.py`: SQL views with every calculated value; `view_models.py` maps them read-only.
- `el_setero_manolo_app/schemas.py`: Pydantic input/output schemas.
- `el_setero_manolo_app/crm/services/`: business logic (companies, interactions, orders, invoices, payments, dashboard, transcription).
- `el_setero_manolo_app/crm/api/`: FastAPI app, JWT auth and routers.
- `el_setero_manolo_app/config.py`: `settings.toml` defaults overridden by `.env` and environment variables (`[transcription] api_key` -> `TRANSCRIPTION_API_KEY`).
- `frontend/`: React + Vite + Tailwind app. Brand tokens (colours, dark mode) are in `src/index.css`; data access only through `src/lib/api.ts`.
- `supabase/config.toml`: Supabase local configuration.
- `migrations/`: Alembic (only manages `public`). If you change a view, add a migration that drops and recreates it.
