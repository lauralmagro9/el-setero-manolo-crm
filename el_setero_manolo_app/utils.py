"""Helpers shared by several modules."""

import logging
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

import httpx
from sqlalchemy import ColumnElement, Enum, Select, Uuid, and_, func, select, true
from sqlalchemy.orm import Mapped, Session, mapped_column

from .config import Section

logger = logging.getLogger(__name__)


def enum_column(cls: type[StrEnum]) -> Enum:
    """Return a column type storing a StrEnum as text, restricted by a CHECK to its values."""
    return Enum(
        cls,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda c: [m.value for m in c],
        length=40,
        name=f"ck_{cls.__name__.lower()}",
    )


def pk_column() -> Mapped[uuid.UUID]:
    """Return a UUID primary-key column generated in Python."""
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def normalize_mime_type(mime_type: str | None) -> str:
    """Return a MIME type lower-cased and without parameters ('audio/webm;codecs=opus' -> 'audio/webm')."""
    return (mime_type or "").split(";", 1)[0].strip().lower()


def clamp_page_size(page_size: int | None, default: int, maximum: int) -> int:
    """Return `page_size` limited to [1, maximum], or `default` when it is not given."""
    if page_size is None:
        return default
    return max(1, min(page_size, maximum))


def paginate(session: Session, query: Select, page: int, page_size: int) -> tuple[list, int]:
    """Return (rows, total) for one page (1-based) of `query`."""
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = session.scalars(query.limit(page_size).offset((page - 1) * page_size)).unique().all()
    return list(rows), total or 0


# Accented letters and what they are searched as (typing "malaga" must find "Málaga")
ACCENTED, PLAIN = "áàäâãéèëêíìïîóòöôõúùüûñç", "aaaaaeeeeiiiiooooouuuunc"
_FOLD = str.maketrans(ACCENTED, PLAIN)


def fold_text(value: str) -> str:
    """Return `value` in lower case and without accents."""
    return value.lower().translate(_FOLD)


def fold_column(column) -> ColumnElement[str]:
    """Return the SQL expression equivalent to `fold_text` for a column."""
    # Capitals are listed too: depending on its locale, the database may not lower accented ones
    return func.lower(func.translate(column, ACCENTED + ACCENTED.upper(), PLAIN + PLAIN))


def matches_search(search: str, *columns) -> ColumnElement[bool]:
    """Return the condition of a search box: every word appears in some of the columns.

    Case and accents are ignored, and the words may be in different columns (first and last name).
    """
    text = fold_column(func.concat_ws(" ", *columns))
    return and_(true(), *(text.contains(word, autoescape=True) for word in fold_text(search).split()))


CENT = Decimal("0.01")


def round_money(value: Decimal) -> Decimal:
    """Round an amount to cents, halves away from zero (the usual rule on invoices)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_totals(
    lines: Iterable[tuple[Decimal, Decimal]], vat_rate: Decimal
) -> tuple[list[Decimal], Decimal, Decimal, Decimal]:
    """Return (line amounts, taxable base, VAT amount, total) for (quantity, unit price) lines.

    Each line is rounded to cents, the base is their sum and the VAT is computed once on the base.
    """
    amounts = [round_money(Decimal(quantity) * Decimal(price)) for quantity, price in lines]
    base = sum(amounts, Decimal("0.00"))
    vat = round_money(base * Decimal(vat_rate))
    return amounts, base, vat, base + vat


@dataclass(frozen=True)
class InvoiceAmounts:
    """Every amount of an invoice or receipt."""

    line_amounts: list[Decimal]
    taxable_base: Decimal
    vat_amount: Decimal
    compensation_amount: Decimal  # REAGP flat-rate compensation (added)
    withholding_amount: Decimal  # IRPF withholding (subtracted)
    total: Decimal


def calculate_invoice_amounts(
    lines: Iterable[tuple[Decimal, Decimal]],
    vat_rate: Decimal,
    compensation_rate: Decimal | None = None,
    withholding_rate: Decimal | None = None,
) -> InvoiceAmounts:
    """Return the amounts of (quantity, unit price) lines, REAGP compensation and IRPF withholding included.

    The compensation is computed on the base; the withholding on base + compensation, each rounded once.
    Total = base + VAT + compensation - withholding.
    """
    amounts, base, vat, gross = calculate_totals(lines, vat_rate)
    compensation = round_money(base * Decimal(compensation_rate or 0))
    withholding = round_money((base + compensation) * Decimal(withholding_rate or 0))
    return InvoiceAmounts(amounts, base, vat, compensation, withholding, gross + compensation - withholding)


PRICE_STEP = Decimal("0.0001")  # unit prices are stored with 4 decimals


def total_factor(vat_rate: Decimal, compensation_rate: Decimal, withholding_rate: Decimal) -> Decimal:
    """What the customer pays per euro of base: 1 + VAT + compensation - withholding on (base + compensation)."""
    vat, compensation, withholding = Decimal(vat_rate), Decimal(compensation_rate), Decimal(withholding_rate)
    return 1 + vat + compensation - (1 + compensation) * withholding


def final_amount(lines: Iterable[tuple[Decimal, Decimal]]) -> Decimal:
    """What the customer pays for (quantity, final unit price) lines: each line rounded to cents, then summed."""
    return sum((round_money(Decimal(q) * Decimal(p)) for q, p in lines), Decimal("0.00"))


def base_prices_for_total(
    lines: list[tuple[Decimal, Decimal]],
    vat_rate: Decimal,
    compensation_rate: Decimal,
    withholding_rate: Decimal,
    target_total: Decimal | None = None,
    fixed: Iterable[tuple[Decimal, Decimal]] = (),
) -> list[Decimal]:
    """Return the base unit prices of (quantity, final unit price) lines so the document totals what was agreed.

    The agreed price is what the customer pays once VAT, the REAGP compensation and the IRPF withholding
    are applied, so each base price is the final one divided by `total_factor`. Rounding may then leave
    the total a few cents away from `target_total` (default: `final_amount(lines)`); the line with the
    largest amount absorbs the difference. `fixed` (quantity, base price) lines are part of the same
    document and count towards its total, but their prices are kept. Some totals cannot be reached exactly (a cent of base can move
    the total two cents): then the closest one is used, the lower on a tie, so the customer never pays more.
    """
    factor = total_factor(vat_rate, compensation_rate, withholding_rate)
    target = final_amount(lines) if target_total is None else Decimal(target_total)
    quantities = [Decimal(q) for q, _ in lines]
    fixed = [(Decimal(q), Decimal(p)) for q, p in fixed]
    prices = [(Decimal(p) / factor).quantize(PRICE_STEP, rounding=ROUND_HALF_UP) for _, p in lines]

    def total(candidate: list[Decimal]) -> Decimal:
        """Total of the document with those base prices."""
        return calculate_invoice_amounts(
            fixed + list(zip(quantities, candidate)), vat_rate, compensation_rate, withholding_rate
        ).total

    if not lines or total(prices) == target:
        return prices
    key = max(range(len(lines)), key=lambda i: quantities[i] * prices[i])
    quantity = quantities[key]
    current = round_money(quantity * prices[key])
    best: tuple[tuple[Decimal, int], Decimal] | None = None
    for cents in range(-10, 11):
        amount = current + CENT * cents
        if amount < 0:
            continue
        # The 4-decimal price whose line rounds to that amount, if there is one
        guess = (amount / quantity).quantize(PRICE_STEP, rounding=ROUND_HALF_UP)
        price = next((p for p in (guess, guess - PRICE_STEP, guess + PRICE_STEP)
                      if p >= 0 and round_money(quantity * p) == amount), None)
        if price is None:
            continue
        candidate = prices[:key] + [price] + prices[key + 1:]
        gap = total(candidate) - target
        rank = (abs(gap), 0 if gap <= 0 else 1)
        if best is None or rank < best[0]:
            best = (rank, price)
    if best is not None:
        prices[key] = best[1]
    return prices


def stored_invoice_amounts(invoice, default_vat_rate: Decimal) -> InvoiceAmounts:
    """Return the amounts of a stored invoice (models.Invoice) from the rates copied into it."""
    rate = Decimal(str(invoice.items[0].tax_rate)) if invoice.items else Decimal(default_vat_rate)
    return calculate_invoice_amounts(
        [(Decimal(i.quantity), Decimal(i.unit_price)) for i in invoice.items], rate,
        invoice.compensation_rate, invoice.withholding_rate,
    )


def strip_sale_code(tax_id: str, prefix: str) -> str:
    """Return the NIF inside a direct-sale code (the code without its prefix and separators)."""
    if prefix and tax_id.upper().startswith(prefix.upper()):
        return tax_id[len(prefix):].lstrip(" -")
    return tax_id


def format_sale_code(tax_id: str, prefix: str, separator: str) -> str:
    """Return a direct-sale code as <prefix><separator><NIF>; a tax id without the prefix stays as is."""
    nif = strip_sale_code(tax_id, prefix)
    return tax_id if nif == tax_id else f"{prefix}{separator}{nif}"


def series_settings(section: Section, table: str, invoice_type: str) -> Section | None:
    """Return the settings of one series in `section.<table>.<invoice_type>`, or None when it has none."""
    value = section.as_dict().get(table, {}).get(invoice_type)
    return Section(value) if isinstance(value, dict) else None


def series_letters(number: int, alphabet: str) -> str:
    """Return the letters of the n-th series (from 1): A..Z, then AA, BB..ZZ, then AAA..."""
    repeats, index = divmod(number - 1, len(alphabet))
    return alphabet[index] * (repeats + 1)


def format_money(value: Decimal | float, symbol: str = "€") -> str:
    """Format an amount the Spanish way: 1.234,50 €."""
    text = f"{Decimal(value):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{text} {symbol}"


def format_quantity(value: Decimal) -> str:
    """Format a quantity without useless zeros, with a decimal comma (10,5 / 3)."""
    text = f"{Decimal(value):f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


class ExportError(Exception):
    """A daily-task script could not finish (bad configuration or the API refused the request)."""


def request_with_retry(cfg: Section, client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    """Send a request, retrying when the server does not answer in time (timeout or connection error).

    The API runs on a free hosting plan that goes to sleep and takes a while to wake up, so the first
    request often times out. Attempts and wait come from `[http_retry]` in settings.toml; the wait
    grows with every attempt. HTTP error statuses are returned as they are, never retried.
    """
    attempts = cfg.http_retry.attempts
    for attempt in range(1, attempts + 1):
        try:
            return client.request(method, url, **kwargs)
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            if attempt == attempts:
                raise
            wait = cfg.http_retry.wait_seconds * attempt
            logger.warning(
                "Sin respuesta de %s (%s); reintento %d/%d en %ds", url, exc or type(exc).__name__, attempt, attempts - 1, wait
            )
            time.sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover


def supabase_login(cfg: Section, client: httpx.Client) -> str:
    """Sign in to Supabase with the configured user and return the access token."""
    if not (cfg.supabase.anon_key and cfg.supabase.username and cfg.supabase.password):
        raise ExportError("Faltan SUPABASE_ANON_KEY, SUPABASE_USERNAME o SUPABASE_PASSWORD en el entorno")
    response = request_with_retry(
        cfg, client, "POST",
        f"{cfg.supabase.url.rstrip('/')}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": cfg.supabase.anon_key},
        json={"email": cfg.supabase.username, "password": cfg.supabase.password},
    )
    if response.status_code != 200:
        raise ExportError(f"No se pudo iniciar sesión en Supabase (HTTP {response.status_code})")
    return response.json()["access_token"]


def fetch_all_pages(
    cfg: Section, client: httpx.Client, url: str, token: str, params: dict, page_size: int, what: str
) -> list[dict]:
    """Read every page of a paginated API listing (`{items, total}`) and return all the items.

    `what` names the listing in the error message when the API refuses the request.
    """
    items: list[dict] = []
    page = 1
    while True:
        response = request_with_retry(
            cfg, client, "GET", url, params={**params, "page": page, "page_size": page_size}, headers={"Authorization": f"Bearer {token}"}
        )
        if response.status_code != 200:
            raise ExportError(f"La API rechazó la lectura de {what} (HTTP {response.status_code})")
        body = response.json()
        items.extend(body["items"])
        if not body["items"] or len(items) >= body["total"]:
            return items
        page += 1


def check_allowed(value: str, allowed: Iterable[str], what: str) -> str:
    """Return `value` written as in `allowed` (case ignored), or raise ValueError naming the options."""
    options = list(allowed)
    match = next((option for option in options if option.lower() == value.strip().lower()), None)
    if match is None:
        raise ValueError(f"{what} «{value}» no está entre las opciones: {', '.join(options)}")
    return match
