from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def catalog(root: Path) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for path in sorted((root / "yql").glob("*.yql")):
        text = path.read_text(encoding="utf-8")
        first = next((line.lstrip("- ").strip() for line in text.splitlines() if line.strip().startswith("--")), path.stem)
        out.append({"name": path.name, "title": first, "path": str(path.relative_to(root)).replace("\\", "/")})
    return out


def read_example(root: Path, name: str) -> dict[str, str]:
    safe = Path(name).name
    path = root / "yql" / safe
    if not path.exists() or path.suffix.lower() != ".yql":
        raise KeyError(name)
    return {"name": safe, "query": path.read_text(encoding="utf-8")}


def analyze_query(query: str) -> dict[str, Any]:
    q = query or ""
    upper = q.upper()
    findings: list[dict[str, str]] = []
    score = 100

    def add(severity: str, code: str, message: str, penalty: int) -> None:
        nonlocal score
        findings.append({"severity": severity, "code": code, "message": message})
        score -= penalty

    if re.search(r"SELECT\s+\*", upper):
        add("high", "SELECT_STAR", "На больших таблицах выбирайте только нужные поля вместо SELECT *.", 18)
    if "WHERE" not in upper:
        add("high", "NO_FILTER", "Нет WHERE: для event-таблиц обычно нужен ранний фильтр по дате/партиции.", 18)
    elif not any(token in upper for token in ["EVENT_DATE", "DATE", "PARTITION"]):
        add("medium", "NO_DATE_FILTER", "WHERE есть, но не видно фильтра по дате/партиции.", 8)
    if "ORDER BY" in upper and "LIMIT" not in upper:
        add("medium", "GLOBAL_SORT", "ORDER BY без LIMIT может провоцировать дорогую глобальную сортировку.", 10)
    if "COUNT(DISTINCT" in upper:
        add("info", "DISTINCT_COST", "COUNT(DISTINCT ...) стоит проверять на cardinality и объём shuffle.", 3)
    if "JOIN" in upper and not any(token in upper for token in ["/*+ MAPJOIN", "BROADCAST", "PREFILTER"]):
        add("medium", "JOIN_STRATEGY", "JOIN найден: зафиксируйте размер правой таблицы, сортировку ключей и стратегию join.", 8)
    if "OVER" in upper and "PARTITION BY" not in upper:
        add("medium", "WINDOW_NO_PARTITION", "Window function без PARTITION BY может создать слишком широкую партицию.", 9)
    if "GROUP BY" in upper and "HAVING" not in upper and "WHERE" not in upper:
        add("medium", "LATE_REDUCTION", "Агрегация идёт без раннего сокращения данных.", 7)
    if "PRAGMA" in upper:
        findings.append({"severity": "good", "code": "PRAGMA_EXPLICIT", "message": "Настройки выполнения заданы явно через PRAGMA."})
    if "$FILTERED" in upper or "PREFILTER" in upper or re.search(r"\$\w+\s*=\s*SELECT", upper):
        findings.append({"severity": "good", "code": "STAGED_QUERY", "message": "Есть staged/pre-filtered подзапрос — хороший паттерн для больших объёмов."})
    if "WINDOW" in upper and "PARTITION BY" in upper:
        findings.append({"severity": "good", "code": "WINDOW_PARTITIONED", "message": "Window definition ограничен PARTITION BY."})

    score = max(0, min(100, score))
    grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D"
    return {
        "score": score,
        "grade": grade,
        "findings": findings,
        "disclaimer": "Статический lint, не YQL parser и не замена EXPLAIN/реальному профилю выполнения на кластере.",
    }
