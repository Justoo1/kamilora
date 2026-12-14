"""The pay arithmetic (``api/v1/payroll/calculation.py``), worked by hand.

Every expected figure below was worked out on paper from the 2024 GRA
monthly bands (490 @ 0%, 110 @ 5%, 130 @ 10%, 3,166.67 @ 17.5%,
16,000 @ 25%, 30,520 @ 30%, the rest @ 35%) and the SSNIT rates (employee
5.5%, employer 13%, Tier 1 13.5%, Tier 2 5%), rounding each figure to 2
places, half up. The working is in each test's comments.
"""

from datetime import date
from decimal import Decimal as D

from api.v1.payroll.calculation import (
    GRA_2024_BANDS,
    Component,
    PayInput,
    Rates,
    compute_pay,
    paye_on,
    q2,
)

FEB = date(2026, 2, 1)
RATES = Rates()


def pay(basic, *components, rates=RATES, period=FEB, **flags):
    return compute_pay(
        PayInput(basic=D(basic), components=tuple(components), **flags),
        rates,
        GRA_2024_BANDS,
        period,
    )


def paye(taxable) -> D:
    return sum((b.tax for b in paye_on(D(taxable), GRA_2024_BANDS)), D("0"))


def test_rounding_is_half_up():
    assert q2(D("368.375")) == D("368.38")
    assert q2(D("0.005")) == D("0.01")
    assert q2(D("2.675")) == D("2.68")  # a float would give 2.67


def test_basic_3000_no_allowances():
    # SSNIT: 5.5% × 3,000 = 165.00; employer 13% = 390.00;
    # Tier 1 13.5% = 405.00; Tier 2 = 165 + 390 − 405 = 150.00 (= 5%).
    # Taxable = 3,000 − 165 = 2,835.00.
    # PAYE: 490 @ 0 = 0; 110 @ 5% = 5.50; 130 @ 10% = 13.00;
    #       2,835 − 730 = 2,105 @ 17.5% = 368.375 → 368.38; total 386.88.
    # Net = 3,000 − 165 − 386.88 = 2,448.12.
    r = pay("3000")
    assert r.gross == D("3000.00")
    assert r.ssnit_base == D("3000.00")
    assert r.employee_ssnit == D("165.00")
    assert r.employer_ssnit == D("390.00")
    assert r.tier1 == D("405.00")
    assert r.tier2 == D("150.00")
    assert r.taxable_income == D("2835.00")
    assert [(b.rate, b.amount, b.tax) for b in r.paye_bands] == [
        (D("0"), D("490.00"), D("0.00")),
        (D("5"), D("110.00"), D("5.50")),
        (D("10"), D("130.00"), D("13.00")),
        (D("17.5"), D("2105.00"), D("368.38")),
    ]
    assert r.paye == D("386.88")
    assert r.total_deductions == D("551.88")
    assert r.net == D("2448.12")


def test_band_edges():
    # Exactly at each edge, then one cedi over.
    assert paye("0") == D("0.00")
    assert paye("490") == D("0.00")
    assert paye("491") == D("0.05")  # 1 @ 5%
    assert paye("600") == D("5.50")  # 110 @ 5%
    assert paye("730") == D("18.50")  # 5.50 + 130 @ 10% = 13.00
    assert paye("731") == D("18.68")  # 18.50 + 1 @ 17.5% = 0.175 → 0.18
    # 730 + 3,166.67 = 3,896.67: 18.50 + 3,166.67 @ 17.5% = 554.16725 → 554.17
    assert paye("3896.67") == D("572.67")
    # + 16,000 @ 25% = 4,000 → 4,572.67 at 19,896.67
    assert paye("19896.67") == D("4572.67")
    # + 30,520 @ 30% = 9,156 → 13,728.67 at 50,416.67
    assert paye("50416.67") == D("13728.67")
    # + 1,000 @ 35% = 350 → 14,078.67
    assert paye("51416.67") == D("14078.67")


def test_ssnit_cap():
    # Basic 8,000 with a monthly cap of 5,000: SSNIT on 5,000 only.
    # Employee 275.00, employer 650.00, Tier 1 675.00, Tier 2 250.00.
    # Taxable = 8,000 − 275 = 7,725.00.
    # PAYE: 18.50 (first 730) + 554.17 (next 3,166.67)
    #       + (7,725 − 3,896.67 = 3,828.33) @ 25% = 957.0825 → 957.08 = 1,529.75.
    # Net = 8,000 − 275 − 1,529.75 = 6,195.25.
    r = pay("8000", rates=Rates(cap=D("5000")))
    assert r.ssnit_base == D("5000.00")
    assert r.employee_ssnit == D("275.00")
    assert r.employer_ssnit == D("650.00")
    assert r.tier1 == D("675.00")
    assert r.tier2 == D("250.00")
    assert r.taxable_income == D("7725.00")
    assert r.paye == D("1529.75")
    assert r.net == D("6195.25")

    # Below the cap the cap changes nothing.
    assert pay("3000", rates=Rates(cap=D("5000"))).net == D("2448.12")


def test_allowances_and_deductions_before_and_after_tax():
    # Basic 2,000; Transport 300 (taxable); Rent 10% of basic = 200 (not
    # taxable); Provident fund 5% of basic = 100 before tax; Loan 150 after.
    # Gross = 2,000 + 300 + 200 = 2,500.
    # SSNIT on basic only: 110.00; employer 260.00; Tier 1 270.00; Tier 2 100.00.
    # Taxable = 2,000 + 300 − 110 − 100 = 2,090.00.
    # PAYE: 18.50 + (2,090 − 730 = 1,360) @ 17.5% = 238.00 → 256.50.
    # Deductions = 110 + 100 + 256.50 + 150 = 616.50; net = 1,883.50.
    r = pay(
        "2000",
        Component("allowance", "Transport", "fixed", D("300")),
        Component("allowance", "Rent", "percent", D("10"), taxable=False),
        Component("deduction", "Provident fund", "percent", D("5"), before_tax=True),
        Component("deduction", "Loan repayment", "fixed", D("150")),
    )
    assert r.total_allowances == D("500.00")
    assert r.taxable_allowances == D("300.00")
    assert r.gross == D("2500.00")
    assert r.employee_ssnit == D("110.00")
    assert r.employer_ssnit == D("260.00")
    assert (r.tier1, r.tier2) == (D("270.00"), D("100.00"))
    assert r.before_tax_deductions == D("100.00")
    assert r.after_tax_deductions == D("150.00")
    assert r.taxable_income == D("2090.00")
    assert r.paye == D("256.50")
    assert r.total_deductions == D("616.50")
    assert r.net == D("1883.50")
    rent = next(ln for ln in r.lines if ln.name == "Rent")
    assert (rent.rate, rent.amount, rent.taxable) == (D("10"), D("200.00"), False)


def test_exemptions():
    # SSNIT exempt: no SSNIT either side; taxable = 3,000;
    # PAYE = 18.50 + 2,270 @ 17.5% = 397.25 → 415.75; net = 2,584.25.
    r = pay("3000", ssnit_exempt=True)
    assert (r.ssnit_base, r.employee_ssnit, r.employer_ssnit) == (
        D("0"),
        D("0"),
        D("0"),
    )
    assert (r.tier1, r.tier2) == (D("0"), D("0"))
    assert r.taxable_income == D("3000.00")
    assert r.paye == D("415.75")
    assert r.net == D("2584.25")

    # PAYE exempt: SSNIT as usual, no PAYE: net = 3,000 − 165 = 2,835.00.
    r = pay("3000", paye_exempt=True)
    assert r.employee_ssnit == D("165.00")
    assert r.paye == D("0") and r.paye_bands == []
    assert r.net == D("2835.00")

    # Both: paid the whole basic.
    assert pay("3000", ssnit_exempt=True, paye_exempt=True).net == D("3000.00")


def test_company_switches():
    # SSNIT off for the company: same as everyone exempt.
    r = pay("3000", rates=Rates(ssnit_enabled=False))
    assert r.employee_ssnit == D("0") and r.paye == D("415.75")
    # PAYE off: no tax even with bands.
    r = pay("3000", rates=Rates(paye_enabled=False))
    assert r.paye == D("0") and r.net == D("2835.00")


def test_tier2_is_the_remainder_so_the_entry_balances():
    # Base 1,234.57: employee 67.90135 → 67.90; employer 160.4941 → 160.49;
    # Tier 1 166.66695 → 166.67; Tier 2 by its own rate would be 61.7285 →
    # 61.73, making 228.40 against 228.39 collected. As the remainder it is
    # 67.90 + 160.49 − 166.67 = 61.72.
    r = pay("1234.57")
    assert r.employee_ssnit == D("67.90")
    assert r.employer_ssnit == D("160.49")
    assert r.tier1 == D("166.67")
    assert r.tier2 == D("61.72")
    assert r.tier1 + r.tier2 == r.employee_ssnit + r.employer_ssnit


def test_taxable_income_never_below_zero_and_net_may_go_negative():
    # Basic 500, before-tax deduction 600: taxable = max(500 − 27.50 − 600, 0) = 0.
    r = pay(
        "500", Component("deduction", "Advance", "fixed", D("600"), before_tax=True)
    )
    assert r.employee_ssnit == D("27.50")
    assert r.taxable_income == D("0.00")
    assert r.paye == D("0")
    assert r.net == D("-127.50")  # 500 − 27.50 − 600; the run refuses it

    # Basic 1,000 and a 2,000 loan after tax: SSNIT 55.00; taxable 945.00;
    # PAYE 18.50 + 215 @ 17.5% = 37.625 → 37.63 = 56.13; net = −1,111.13.
    r = pay("1000", Component("deduction", "Loan", "fixed", D("2000")))
    assert r.paye == D("56.13")
    assert r.net == D("-1111.13")


def test_component_months():
    # Bonus March–May 2026 counts in those months only.
    bonus = Component(
        "allowance",
        "Bonus",
        "fixed",
        D("100"),
        start_month=date(2026, 3, 1),
        end_month=date(2026, 5, 1),
    )
    assert pay("1000", bonus, period=date(2026, 2, 1)).total_allowances == D("0")
    assert pay("1000", bonus, period=date(2026, 3, 1)).total_allowances == D("100.00")
    assert pay("1000", bonus, period=date(2026, 5, 1)).total_allowances == D("100.00")
    assert pay("1000", bonus, period=date(2026, 6, 1)).total_allowances == D("0")


def test_percent_component_rounds_half_up():
    # 2.5% of 1,234.50 = 30.8625 → 30.86; 7.5% = 92.5875 → 92.59.
    r = pay(
        "1234.50",
        Component("allowance", "A", "percent", D("2.5")),
        Component("allowance", "B", "percent", D("7.5")),
    )
    assert [ln.amount for ln in r.lines] == [D("30.86"), D("92.59")]
    assert r.total_allowances == D("123.45")
