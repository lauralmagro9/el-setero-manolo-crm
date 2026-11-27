"""Tests for the invoice PDF."""

import io
from datetime import date
from decimal import Decimal

from pypdf import PdfReader

from el_setero_manolo_app import enums as e
from el_setero_manolo_app import models as m
from el_setero_manolo_app.crm.services.invoice_pdf import render_invoice_pdf, render_traceability_pdf


def build_invoice(number="VDA2026-0001", invoice_type=e.InvoiceType.VDA, tax_rate="0", reagp=False) -> m.Invoice:
    """Return an in-memory invoice with one line (10 kg of boletus at 20 EUR/kg, VDA without VAT by default).

    With `reagp` it is a VDA receipt to a company: 12 % compensation and 2 % IRPF withholding.
    """
    invoice = m.Invoice(
        buyer_type=e.BuyerType.COMPANY if reagp else e.BuyerType.INDIVIDUAL,
        compensation_rate=Decimal("0.12") if reagp else Decimal("0"),
        withholding_rate=Decimal("0.02") if reagp else Decimal("0"),
        invoice_type=invoice_type, invoice_number=number, issue_date=date(2026, 11, 11),
        customer_name="Pedro Pérez García", customer_tax_id="12345678Z",
        customer_address="Calle Mayor 1, Algeciras", operation_date=date(2026, 11, 5),
    )
    invoice.items = [m.InvoiceItem(
        position=0, product_name="Boletus edulis", description="Boletus frescos de calidad extra",
        quantity=Decimal("10"), unit="kg", unit_price=Decimal("20"), tax_rate=Decimal(tax_rate),
    )]
    return invoice


def pdf_text(data: bytes) -> str:
    """Extract the text of every page of a PDF, with line breaks collapsed into single spaces."""
    return " ".join(" ".join(page.extract_text().split()) for page in PdfReader(io.BytesIO(data)).pages)


class TestRenderInvoicePdf:
    """Tests for render_invoice_pdf."""

    def test_0_is_a_pdf(self, issuer):
        """The output is a valid one-page PDF."""
        data = render_invoice_pdf(build_invoice())
        assert data.startswith(b"%PDF")
        assert len(PdfReader(io.BytesIO(data)).pages) == 1

    def test_1_contains_the_spec_content(self, issuer):
        """A VDA receipt has number, title, parties, line and total, and no mention of invoice or VAT."""
        text = pdf_text(render_invoice_pdf(build_invoice()))
        for expected in ("VDA2026-0001", "Recibo Venta Directa", "Manuel Test Titular", "VDA-00000000X",
                         "Pedro Pérez García", "12345678Z", "Calle Mayor 1", "Boletus edulis",
                         "Boletus frescos de calidad extra", "10 kg", "Fecha de expedición: 11/11/2026",
                         "Fecha de operación: 05/11/2026", "20,00 €", "Total 200,00 €"):
            assert expected in text, expected
        for absent in ("Factura", "IVA", "Base imponible", "220,00 €"):
            assert absent not in text, absent

    def test_2_no_email_or_phone_is_printed(self, issuer):
        """The customer block only has name, tax id and address."""
        text = pdf_text(render_invoice_pdf(build_invoice()))
        assert "Correo" not in text and "Teléfono" not in text and "@" not in text

    def test_3_special_characters_do_not_break_it(self, issuer):
        """Text with markup characters is escaped instead of crashing the layout."""
        invoice = build_invoice()
        invoice.customer_name = "Bar <Los & Amigos>"
        assert "Los & Amigos" in pdf_text(render_invoice_pdf(invoice))

    def test_4_series_with_vat_shows_base_and_vat(self, issuer):
        """An invoice of a series with VAT keeps the VAT column, the taxable base and the VAT line."""
        invoice = build_invoice("AGR-2026-0001", e.InvoiceType.AGRARIAN, tax_rate="0.10")
        text = pdf_text(render_invoice_pdf(invoice))
        for expected in ("Factura Agraria", "IVA (10%)", "Base imponible", "200,00 €", "20,00 €", "220,00 €"):
            assert expected in text, expected

    def test_5_reagp_receipt(self, issuer):
        """A VDA receipt to a company has the REAGP title, compensation, withholding, legend and signature box."""
        text = pdf_text(render_invoice_pdf(build_invoice(reagp=True)))
        for expected in ("RECIBO RECOLECTOR REAGP", "Base imponible 200,00 €", "Compensación REAGP (12%) 24,00 €",
                         "Retención IRPF (2%) -4,48 €", "Total recibo 219,52 €",
                         "Régimen Especial de Agricultura, Ganadería y Pesca", "Firma del titular de la explotación"):
            assert expected in text, expected
        assert "IVA (" not in text and "Recibo Venta Directa" not in text

    def test_6_individual_receipt_has_no_reagp_content(self, issuer):
        """The receipt to an individual stays as it was: no compensation, withholding or signature box."""
        text = pdf_text(render_invoice_pdf(build_invoice()))
        for absent in ("REAGP", "Retención", "Firma"):
            assert absent not in text, absent

    def test_7_reagp_prints_the_nif_without_the_sale_code(self, issuer):
        """The company receipt shows the NIF only; the individual one keeps the whole code."""
        company = pdf_text(render_invoice_pdf(build_invoice(reagp=True)))
        assert "NIF: 00000000X" in company and "VDA00000000X" not in company
        assert "VDA-00000000X" in pdf_text(render_invoice_pdf(build_invoice()))


class TestRenderTraceabilityPdf:
    """Tests for render_traceability_pdf."""

    def test_0_content_without_prices(self, issuer):
        """It has its number, sale code, parties, date, species and weight; no prices, total, signature or municipality."""
        invoice = build_invoice("A-0001", reagp=True)
        invoice.items[0].species = "Boletus edulis Bull."
        invoice.traceability_number = "VDA2026-0001"
        invoice.items[0].quantity = Decimal("10.250")
        text = pdf_text(render_traceability_pdf(invoice))
        for expected in ("DOCUMENTO DE TRAZABILIDAD", "VDA-00000000X", "Manuel Test Titular", "Pedro Pérez García",
                         "12345678Z", "05/11/2026", "Boletus edulis Bull.", "Nº: VDA2026-0001",
                         "10,25 kg", "Recibo asociado Nº: A-0001"):
            assert expected in text, expected
        for absent in ("€", "PRECIO", "IVA", "IRPF", "Peso total", "Firma", "Municipio"):
            assert absent not in text, absent

class TestReagpSellerBlock:
    """Tests for the seller block of REAGP receipts."""

    def test_0_name_home_address_and_operation_place(self, issuer):
        """No holder label or farm address: name, own address and place of operation."""
        text = pdf_text(render_invoice_pdf(build_invoice(reagp=True)))
        assert "Dirección: Calle Prueba 1, Cádiz" in text
        assert "Lugar de la operación: Parauta (España)" in text
        assert "Agricultor titular de la explotación" not in text
        assert "Dirección de la explotación" not in text

    def test_1_individual_receipt_is_unchanged(self, issuer):
        """The receipt to an individual keeps the holder label and farm address."""
        text = pdf_text(render_invoice_pdf(build_invoice()))
        assert "Agricultor titular de la explotación" in text
        assert "Dirección de la explotación: Parauta (España)" in text
        assert "Lugar de la operación" not in text and "Calle Prueba" not in text

class TestTicketPdf:
    """Tests for the VDA ticket to an individual."""

    def test_0_no_customer_block(self, issuer):
        """Same receipt without the customer's fiscal data."""
        invoice = build_invoice()
        invoice.customer_name = invoice.customer_tax_id = invoice.customer_address = None
        text = pdf_text(render_invoice_pdf(invoice))
        assert "Recibo Venta Directa" in text and "Total 200,00 €" in text
        for absent in ("Cliente", "NIF/CIF"):
            assert absent not in text, absent
