"""Salary Normalization Pipeline for Indian and International Bands."""

import re
from typing import Optional
from jobscrap.core.models import SalaryRange


_MONEY_AMOUNT = r"(\d[\d,]*(?:\.\d+)?)\s*([km]?)"
_CURRENCY_MARKER = r"(?:(?:USD|GBP|EUR|CAD|AUD|SGD|JPY|INR|CHF|NZD|AED|CNY|HKD|BRL)\s*|(?:US\$|CA\$|C\$|A\$|[$£€₹])\s*)?"


def _currency(text: str) -> Optional[str]:
    upper = text.upper()
    for code, patterns in (
        ("CAD", (r"\bCAD\b", r"\bCA?\$")),
        ("AUD", (r"\bAUD\b", r"\bA\$")),
        ("USD", (r"\bUSD\b", r"\bUS\$", r"\$")),
        ("GBP", (r"\bGBP\b", r"£")),
        ("EUR", (r"\bEUR\b", r"€")),
        ("SGD", (r"\bSGD\b",)),
        ("JPY", (r"\bJPY\b", r"¥")),
        ("INR", (r"\bINR\b", r"₹", r"\bRS\.?\b")),
        ("CHF", (r"\bCHF\b",)),
        ("NZD", (r"\bNZD\b",)),
        ("AED", (r"\bAED\b",)),
        ("CNY", (r"\bCNY\b", r"\bRMB\b")),
        ("HKD", (r"\bHKD\b",)),
        ("BRL", (r"\bBRL\b", r"\bR\$")),
    ):
        if any(re.search(pattern, upper) for pattern in patterns):
            return code
    return None


def _amount(value: str, suffix: str) -> float:
    number = float(value.replace(",", ""))
    multiplier = {"k": 1000, "m": 1000000}.get(suffix.lower(), 1)
    return number * multiplier


def parse_salary(text: Optional[str]) -> Optional[SalaryRange]:
    """Parse salary amounts while preserving native currency and pay period."""
    if not text:
        return None

    clean = text.lower().replace(",", "")
    
    # 1. Lakhs / LPA range (e.g. 12 - 20 LPA, 8 to 14 Lakhs, 10-15L CTC)
    lakh_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*(?:lakhs?|lpa|l\s*p\.?a\.?|l\s*ctc)\b", clean)
    if lakh_match:
        min_v = int(float(lakh_match.group(1)) * 100000)
        max_v = int(float(lakh_match.group(2)) * 100000)
        return SalaryRange(
            min_inr=min_v, max_inr=max_v, currency="INR", raw_text=text,
            min_amount=min_v, max_amount=max_v, period="annual",
        )

    # 2. Single Lakh / LPA (e.g. 15 LPA, 12L CTC)
    single_lakh = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lpa|l\s*p\.?a\.?|l\s*ctc)\b", clean)
    if single_lakh:
        val = int(float(single_lakh.group(1)) * 100000)
        return SalaryRange(
            min_inr=val, max_inr=val, currency="INR", raw_text=text,
            min_amount=val, max_amount=val, period="annual",
        )

    # 3. Global currencies retain native amounts; values are never silently converted.
    currency = _currency(text)
    if currency and currency != "INR":
        range_match = re.search(
            rf"{_CURRENCY_MARKER}{_MONEY_AMOUNT}\s*(?:-|–|to)\s*{_CURRENCY_MARKER}{_MONEY_AMOUNT}",
            text,
            flags=re.IGNORECASE,
        )
        if range_match:
            low = _amount(range_match.group(1), range_match.group(2))
            high = _amount(range_match.group(3), range_match.group(4))
        else:
            single_match = re.search(
                rf"{_CURRENCY_MARKER}{_MONEY_AMOUNT}",
                text,
                flags=re.IGNORECASE,
            )
            if not single_match:
                return SalaryRange(currency=currency, raw_text=text)
            low = high = _amount(single_match.group(1), single_match.group(2))

        period = "annual"
        if re.search(r"\b(?:per\s+month|monthly|/month|/mo)\b", clean):
            period = "monthly"
        elif re.search(r"\b(?:per\s+hour|hourly|/hour|/hr)\b", clean):
            period = "hourly"
        return SalaryRange(
            currency=currency,
            raw_text=text,
            min_amount=low,
            max_amount=high,
            period=period,
        )

    # 4. Rupee symbols (₹30,000 - ₹50,000 / month or annual)
    rupees = re.findall(r"(?:₹|rs\.?)\s*(\d+)", clean)
    if len(rupees) >= 2:
        v1, v2 = int(rupees[0]), int(rupees[1])
        if v1 < 100000:  # Monthly -> convert to annual
            v1, v2 = v1 * 12, v2 * 12
        return SalaryRange(
            min_inr=v1, max_inr=v2, currency="INR", raw_text=text,
            min_amount=v1, max_amount=v2, period="annual",
        )
    elif len(rupees) == 1:
        v = int(rupees[0])
        if v < 100000:
            v *= 12
        return SalaryRange(
            min_inr=v, max_inr=v, currency="INR", raw_text=text,
            min_amount=v, max_amount=v, period="annual",
        )

    if currency == "INR":
        range_match = re.search(
            rf"{_CURRENCY_MARKER}{_MONEY_AMOUNT}\s*(?:-|–|to)\s*{_CURRENCY_MARKER}{_MONEY_AMOUNT}",
            text,
            flags=re.IGNORECASE,
        )
        if range_match:
            low = int(_amount(range_match.group(1), range_match.group(2)))
            high = int(_amount(range_match.group(3), range_match.group(4)))
        else:
            single_match = re.search(
                rf"{_CURRENCY_MARKER}{_MONEY_AMOUNT}",
                text,
                flags=re.IGNORECASE,
            )
            if not single_match:
                return SalaryRange(currency="INR", raw_text=text)
            low = high = int(_amount(single_match.group(1), single_match.group(2)))
        if re.search(r"\b(?:per\s+month|monthly|/month|/mo)\b", clean):
            low *= 12
            high *= 12
        return SalaryRange(
            min_inr=low,
            max_inr=high,
            currency="INR",
            raw_text=text,
            min_amount=low,
            max_amount=high,
            period="annual",
        )

    return SalaryRange(raw_text=text)
