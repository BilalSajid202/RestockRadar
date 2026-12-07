import re
from typing import Literal

URDU_CHAR_PATTERN = re.compile(r"[\u0600-\u06FF]")


def detect_language(text: str, explicit_language: str | None = None) -> Literal["en", "ur"]:
    """Detect English vs Urdu based on explicit preference or Arabic/Urdu script characters."""
    if explicit_language in ("en", "ur"):
        return explicit_language  # type: ignore[return-value]
    if text and URDU_CHAR_PATTERN.search(text):
        return "ur"
    return "en"


def format_grounded_response_ur(
    observed_facts: str,
    ai_interpretation: str,
    has_data: bool = True,
) -> tuple[str, str, str]:
    """
    Format natural Urdu response while preserving SKU names, IDs, timestamps, and numbers.
    """
    if not has_data:
        facts_ur = "موجودہ ڈیٹا بیس ریکارڈز میں اس سوال کے لیے کوئی مشاہدہ دستیاب نہیں ہے۔"
        interp_ur = "براہِ کرم شیلف کی نئی تصویر اپ لوڈ کریں یا کیمرہ ری چیک شیڈول کریں۔"
        full = f"مشاہدہ شدہ حقائق:\n{facts_ur}\n\nAI تجزیہ:\n{interp_ur}"
        return facts_ur, interp_ur, full

    facts_ur = f"مشاہدہ شدہ ریکارڈز: {observed_facts}"
    interp_ur = (
        f"تجزیہ: {ai_interpretation} "
        "(نوٹ: یہ اعداد و شمار صرف کیمرے کے منظر میں نظر آنے والی اشیاء کی نشاندہی کرتے ہیں، "
        "مکمل اسٹور انوینٹری یا تصدیق شدہ فروخت ثابت نہیں کرتے۔)"
    )
    full = f"مشاہدہ شدہ حقائق:\n{facts_ur}\n\nAI تجزیہ:\n{interp_ur}"
    return facts_ur, interp_ur, full
