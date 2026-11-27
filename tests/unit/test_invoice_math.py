"""Tests for the invoice amount helpers."""

from decimal import Decimal

from el_setero_manolo_app.utils import calculate_invoice_amounts, calculate_totals, format_money, format_quantity, format_sale_code, round_money, series_letters, strip_sale_code


class TestCalculateTotals:
    """Tests for calculate_totals."""

    def test_0_example_of_the_spec(self):
        """10 kg at 20 EUR/kg with 10 % VAT: base 200, VAT 20, total 220."""
        amounts, base, vat, total = calculate_totals([(Decimal("10"), Decimal("20"))], Decimal("0.10"))
        assert amounts == [Decimal("200.00")]
        assert (base, vat, total) == (Decimal("200.00"), Decimal("20.00"), Decimal("220.00"))

    def test_1_lines_are_rounded_to_cents_then_summed(self):
        """Each line is rounded to cents (half up) before adding them."""
        amounts, base, vat, total = calculate_totals(
            [(Decimal("0.333"), Decimal("1.5")), (Decimal("2"), Decimal("0.005"))], Decimal("0.10")
        )
        assert amounts == [Decimal("0.50"), Decimal("0.01")]
        assert base == Decimal("0.51")
        assert vat == Decimal("0.05")
        assert total == Decimal("0.56")

    def test_2_vat_is_computed_once_on_the_base(self):
        """VAT is rounded on the base, not per line."""
        lines = [(Decimal("1"), Decimal("0.15"))] * 3
        _, base, vat, _ = calculate_totals(lines, Decimal("0.10"))
        assert base == Decimal("0.45")
        assert vat == Decimal("0.05")  # 0.045 rounds up; per line it would be 3 x 0.02 = 0.06

    def test_3_round_money_half_up(self):
        """2.675 becomes 2.68 (plain half-up, no bankers rounding)."""
        assert round_money(Decimal("2.675")) == Decimal("2.68")


class TestCalculateInvoiceAmounts:
    """Tests for calculate_invoice_amounts (REAGP compensation and IRPF withholding)."""

    def test_0_reagp_example(self):
        """4000 kg at 0.50: base 2000 + 12 % compensation 240 - 2 % IRPF on 2240 (44.80) = 2195.20."""
        result = calculate_invoice_amounts([(Decimal("4000"), Decimal("0.50"))], Decimal("0"),
                                           Decimal("0.12"), Decimal("0.02"))
        assert result.taxable_base == Decimal("2000.00")
        assert result.compensation_amount == Decimal("240.00")
        assert result.withholding_amount == Decimal("44.80")
        assert result.total == Decimal("2195.20")

    def test_1_without_rates_matches_calculate_totals(self):
        """With no compensation or withholding the total is base + VAT."""
        lines = [(Decimal("10"), Decimal("20"))]
        result = calculate_invoice_amounts(lines, Decimal("0.10"))
        assert (result.compensation_amount, result.withholding_amount) == (Decimal("0"), Decimal("0"))
        assert result.total == calculate_totals(lines, Decimal("0.10"))[3]


class TestStripSaleCode:
    """Tests for strip_sale_code."""

    def test_0_prefix_and_separator_are_removed(self):
        """"VDA12345678Z" and "VDA-12345678Z" give the NIF; a plain NIF stays."""
        for code in ("VDA12345678Z", "VDA-12345678Z", "12345678Z"):
            assert strip_sale_code(code, "VDA") == "12345678Z"


class TestFormatSaleCode:
    """Tests for format_sale_code."""

    def test_0_prefix_and_nif_are_separated(self):
        """With or without separator in the configured value the result is VDA-NIF; a plain NIF stays."""
        for code in ("VDA12345678Z", "VDA-12345678Z", "VDA 12345678Z"):
            assert format_sale_code(code, "VDA", "-") == "VDA-12345678Z"
        assert format_sale_code("12345678Z", "VDA", "-") == "12345678Z"


class TestSeriesLetters:
    """Tests for series_letters."""

    def test_0_letters_repeat_after_z(self):
        """A, B ... Z, then AA, BB ... and AAA."""
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        assert [series_letters(n, alphabet) for n in (1, 2, 26, 27, 28, 53)] == ["A", "B", "Z", "AA", "BB", "AAA"]


class TestFormatting:
    """Tests for the Spanish number formats."""

    def test_0_money(self):
        """Thousands with dots, decimals with a comma, euro sign at the end."""
        assert format_money(Decimal("1234.5")) == "1.234,50 €"

    def test_1_quantity(self):
        """Trailing zeros are dropped and the decimal separator is a comma."""
        assert format_quantity(Decimal("10.000")) == "10"
        assert format_quantity(Decimal("2.500")) == "2,5"
