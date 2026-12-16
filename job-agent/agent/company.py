"""지원 금지 회사(과거/현재 재직 + 별도 금지) 판별.

AI에 맡기지 않고 결정적(deterministic) 규칙으로 먼저 판단한다.
- 정확히 일치(정규화 후)  -> blocked  (무조건 제외)
- 부분 포함 관계           -> ambiguous (보류)
- 회사명을 알 수 없음      -> ambiguous (보류)
"""
from __future__ import annotations

import re

_LEGAL_FORMS = re.compile(
    r"\(\s*주\s*\)|㈜|주식회사|\(\s*유\s*\)|유한회사|유한책임회사|\(\s*재\s*\)|재단법인|\(\s*사\s*\)|사단법인|"
    r"\(\s*합\s*\)|합자회사|"
    r"\bco\.?\s*,?\s*ltd\.?|\bcorporation\b|\bcorp\.?|\binc\.?|\bltd\.?|\blimited\b|\bllc\b|\bgmbh\b",
    re.IGNORECASE,
)
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)

BLOCKED = "blocked"
AMBIGUOUS = "ambiguous"
CLEAR = "clear"


def normalize(name: str) -> str:
    if not name:
        return ""
    s = _LEGAL_FORMS.sub(" ", name)
    s = _NON_WORD.sub("", s)
    return s.lower()


def _alias_table(blocked_companies: list) -> list[tuple[str, str]]:
    """[(정규화된 별칭, 대표 회사명)]"""
    table = []
    for entry in blocked_companies or []:
        if isinstance(entry, str):
            entry = {"name": entry}
        main = str(entry.get("name", "")).strip()
        for alias in [main, *(entry.get("aliases") or [])]:
            n = normalize(str(alias))
            if n:
                table.append((n, main))
    return table


def check_company(names: list[str], blocked_companies: list) -> tuple[str, str]:
    """공고에서 얻은 회사명 후보들을 금지 목록과 비교한다.

    반환: (상태, 설명)
    """
    candidates = [normalize(n) for n in names if n and normalize(n)]
    if not candidates:
        return AMBIGUOUS, "기업명을 확인할 수 없음"

    table = _alias_table(blocked_companies)
    # 1) 정확 일치 -> 무조건 제외
    for c in candidates:
        for alias, main in table:
            if c == alias:
                return BLOCKED, f"과거/현재 재직 회사 ({main})"
    # 2) 포함 관계 -> 동일 기업 여부 불명확 -> 보류
    for c in candidates:
        for alias, main in table:
            shorter = min(len(c), len(alias))
            if shorter >= 2 and (alias in c or c in alias):
                return AMBIGUOUS, f"재직 회사와 동일 기업 여부 불명확 ({main} ↔ {c})"
    return CLEAR, ""
