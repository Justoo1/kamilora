"""One employee's pay for one month: the Ghana PAYE and SSNIT arithmetic.

A pure function of its inputs (no database), so every figure on a payslip
can be checked by hand and unit-tested:

- gross            = basic + every allowance
- insurable base   = min(basic, cap) (no cap: basic)
- employee SSNIT   = employee rate × insurable base
- taxable income   = basic + taxable allowances − employee SSNIT
                     − before-tax deductions, never below 0
- PAYE             = the monthly bands applied to taxable income, band by band
- net              = gross − employee SSNIT − before-tax deductions − PAYE
                     − after-tax deductions
- employer SSNIT   = employer rate × insurable base
- Tier 1           = Tier 1 rate × insurable base
- Tier 2           = employee SSNIT + employer SSNIT − Tier 1

Every figure is rounded to 2 decimal places, half up, as it is worked out,
and later figures are worked out from the rounded ones, so a payslip always
adds up as printed. Tier 2 is the remainder rather than its own rate times
the base: Tier 1 + Tier 2 must equal the two contributions exactly, or the
pay run's journal entry would be out by a cedi-pesewa whenever the rounding
of the four rates disagrees (a base of 1,234.57 gives 67.90 + 160.49 =
228.39, but 166.67 + 61.73 = 228.40). With the rates validated so that Tier 1
+ Tier 2 = employee + employer, the remainder is the Tier 2 rate × base to
within that rounding.

A percentage component is a percentage of basic salary. A component is
counted in a month when the month falls between its optional start and end
months. An SSNIT-exempt employee pays and attracts no SSNIT; a PAYE-exempt
one pays no PAYE; a company that switches either off (outside Ghana) does the
same for everyone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def q2(value: Decimal) -> Decimal:
    """Round to 2 decimal places, half up."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def pct(rate: Decimal, base: Decimal) -> Decimal:
    """``rate`` percent of ``base``, rounded."""
    return q2(Decimal(base) * Decimal(rate) / HUNDRED)


@dataclass(frozen=True)
class Rates:
    """The company's SSNIT and PAYE settings, as percentages."""

    ssnit_enabled: bool = True
    paye_enabled: bool = True
    employee_rate: Decimal = Decimal("5.50")
    employer_rate: Decimal = Decimal("13.00")
    tier1_rate: Decimal = Decimal("13.50")
    tier2_rate: Decimal = Decimal("5.00")
    #: Monthly cap on insurable earnings; None = no cap.
    cap: Decimal | None = None


@dataclass(frozen=True)
class Band:
    """A slice of monthly taxable income: ``width`` cedis (None = the rest)
    taxed at ``rate`` percent."""

    width: Decimal | None
    rate: Decimal


#: GRA monthly PAYE bands for residents, effective 1 January 2024.
GRA_2024_BANDS: tuple[Band, ...] = (
    Band(Decimal("490.00"), Decimal("0")),
    Band(Decimal("110.00"), Decimal("5")),
    Band(Decimal("130.00"), Decimal("10")),
    Band(Decimal("3166.67"), Decimal("17.5")),
    Band(Decimal("16000.00"), Decimal("25")),
    Band(Decimal("30520.00"), Decimal("30")),
    Band(None, Decimal("35")),
)


@dataclass(frozen=True)
class Component:
    """An allowance or deduction on a pay profile."""

    kind: str  # "allowance" | "deduction"
    name: str
    amount_type: str  # "fixed" | "percent"
    amount: Decimal
    taxable: bool = True  # allowances
    before_tax: bool = False  # deductions
    start_month: date | None = None
    end_month: date | None = None

    def applies_in(self, period: date) -> bool:
        month = period.replace(day=1)
        if self.start_month is not None and month < self.start_month.replace(day=1):
            return False
        return self.end_month is None or month <= self.end_month.replace(day=1)


@dataclass(frozen=True)
class PayInput:
    basic: Decimal
    components: tuple[Component, ...] = ()
    ssnit_exempt: bool = False
    paye_exempt: bool = False


@dataclass
class Line:
    """A component as it was counted this month."""

    kind: str
    name: str
    amount_type: str
    rate: Decimal | None  # the percentage, for a percent component
    amount: Decimal
    taxable: bool
    before_tax: bool

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "name": self.name,
            "amount_type": self.amount_type,
            "rate": str(self.rate) if self.rate is not None else None,
            "amount": str(self.amount),
            "taxable": self.taxable,
            "before_tax": self.before_tax,
        }


@dataclass
class BandTax:
    """How much of the taxable income fell in a band, and the tax on it."""

    rate: Decimal
    amount: Decimal
    tax: Decimal

    def as_dict(self) -> dict:
        return {
            "rate": str(self.rate),
            "amount": str(self.amount),
            "tax": str(self.tax),
        }


@dataclass
class PayResult:
    basic: Decimal
    total_allowances: Decimal
    taxable_allowances: Decimal
    gross: Decimal
    ssnit_base: Decimal
    employee_ssnit: Decimal
    before_tax_deductions: Decimal
    taxable_income: Decimal
    paye: Decimal
    after_tax_deductions: Decimal
    total_deductions: Decimal
    net: Decimal
    employer_ssnit: Decimal
    tier1: Decimal
    tier2: Decimal
    lines: list[Line] = field(default_factory=list)
    paye_bands: list[BandTax] = field(default_factory=list)


def paye_on(taxable: Decimal, bands: tuple[Band, ...] | list[Band]) -> list[BandTax]:
    """The tax in each band on ``taxable`` income. Each band's tax is rounded;
    PAYE is their sum. Income beyond a table with no open-ended last band is
    not taxed further (validation keeps every stored table open-ended)."""
    remaining = max(Decimal(taxable), ZERO)
    out: list[BandTax] = []
    for band in bands:
        if remaining <= 0:
            break
        portion = remaining if band.width is None else min(remaining, band.width)
        out.append(
            BandTax(
                rate=Decimal(band.rate), amount=q2(portion), tax=pct(band.rate, portion)
            )
        )
        remaining -= portion
    return out


def compute_pay(
    inp: PayInput,
    rates: Rates,
    bands: tuple[Band, ...] | list[Band],
    period: date,
) -> PayResult:
    """Work out one payslip. ``bands`` may be empty when PAYE is off or the
    employee is exempt. Net may come out negative: the caller refuses it."""
    basic = q2(inp.basic)
    lines: list[Line] = []
    for c in inp.components:
        if not c.applies_in(period):
            continue
        if c.amount_type == "percent":
            amount = pct(c.amount, basic)
            rate = Decimal(c.amount)
        else:
            amount = q2(c.amount)
            rate = None
        allowance = c.kind == "allowance"
        lines.append(
            Line(
                kind=c.kind,
                name=c.name,
                amount_type=c.amount_type,
                rate=rate,
                amount=amount,
                taxable=bool(c.taxable) if allowance else False,
                before_tax=bool(c.before_tax) if not allowance else False,
            )
        )

    allowances = [ln for ln in lines if ln.kind == "allowance"]
    deductions = [ln for ln in lines if ln.kind == "deduction"]
    total_allowances = sum((ln.amount for ln in allowances), ZERO)
    taxable_allowances = sum((ln.amount for ln in allowances if ln.taxable), ZERO)
    before_tax = sum((ln.amount for ln in deductions if ln.before_tax), ZERO)
    after_tax = sum((ln.amount for ln in deductions if not ln.before_tax), ZERO)
    gross = basic + total_allowances

    ssnit_applies = rates.ssnit_enabled and not inp.ssnit_exempt
    if ssnit_applies:
        base = basic if rates.cap is None else min(basic, q2(rates.cap))
        employee_ssnit = pct(rates.employee_rate, base)
        employer_ssnit = pct(rates.employer_rate, base)
        tier1 = pct(rates.tier1_rate, base)
        tier2 = employee_ssnit + employer_ssnit - tier1
    else:
        base = employee_ssnit = employer_ssnit = tier1 = tier2 = ZERO

    taxable_income = max(basic + taxable_allowances - employee_ssnit - before_tax, ZERO)
    paye_applies = rates.paye_enabled and not inp.paye_exempt
    paye_bands = paye_on(taxable_income, bands) if paye_applies else []
    paye = sum((b.tax for b in paye_bands), ZERO)

    total_deductions = employee_ssnit + before_tax + paye + after_tax
    net = gross - total_deductions
    return PayResult(
        basic=basic,
        total_allowances=total_allowances,
        taxable_allowances=taxable_allowances,
        gross=gross,
        ssnit_base=base,
        employee_ssnit=employee_ssnit,
        before_tax_deductions=before_tax,
        taxable_income=taxable_income,
        paye=paye,
        after_tax_deductions=after_tax,
        total_deductions=total_deductions,
        net=net,
        employer_ssnit=employer_ssnit,
        tier1=tier1,
        tier2=tier2,
        lines=lines,
        paye_bands=paye_bands,
    )
