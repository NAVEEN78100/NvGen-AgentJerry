"""Related-file recommendations for an analysis.

Given the file being analysed and a search prompt, score every *other* spreadsheet
the workspace has uploaded and explain each score in plain words. Purely local and
deterministic (no AI service, no network): token overlap between the prompt and a
file's name/columns/sample values, shared column names, shared inferred roles
(email, status, amount ...) and shared cell values."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from ..models import DataFile
from ..tools.spreadsheet import infer_roles, read_table

MAX_PROMPT = 300
MAX_FILES_SCANNED = 30
MAX_RESULTS = 5
MIN_SCORE = 0.2

_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "find", "file", "files", "related", "relevant", "csv", "xlsx",
    "sheet", "spreadsheet", "data", "focus", "about", "look", "search", "show", "any", "all", "your", "other",
    "uploaded", "columns", "column", "are", "was", "has", "have", "into", "using", "based", "records", "record",
}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(h).lower())


def tokens(text: str) -> set[str]:
    out: set[str] = set()
    for w in re.findall(r"[a-z0-9]+", str(text).lower().replace("_", " ")):
        if len(w) < 3 or w in _STOP:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w)
    return out


def suggest_prompt(file_name: str | None, columns: list[str], roles: dict[str, str], entity: dict | None) -> str:
    """The prompt the agent writes by itself; the user can edit it before searching."""
    stem = re.sub(r"[_-]+", " ", file_name.rsplit(".", 1)[0]).strip() if file_name else ""
    subject = stem or (entity or {}).get("plural") or "this data"
    cols = ", ".join(columns[:6])
    focus = [roles[r] for r in ("status", "amount", "owner", "industry", "source", "role") if roles.get(r)][:3]
    text = f"Files related to {subject}"
    if cols:
        text += f" — columns: {cols}"
    if focus:
        text += f". Focus on {', '.join(focus)}."
    return text[:MAX_PROMPT]


def clean_prompt(text: str | None) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:MAX_PROMPT]


def _haystack(name: str, columns: list[str], rows: list[dict]) -> set[str]:
    toks = tokens(name) | {t for c in columns for t in tokens(c)}
    for r in rows[:100]:
        for v in r.values():
            if v and len(str(v)) <= 40:
                toks |= tokens(v)
    return toks


def _values(rows: list[dict], col: str) -> set[str]:
    return {str(r.get(col, "")).strip().lower() for r in rows[:2000] if str(r.get(col, "")).strip()}


def search(db, org_id: str, current_file_id: str | None, prompt: str, k: int = MAX_RESULTS) -> dict[str, Any]:
    """Rank the workspace's other files for `prompt`. Returns {results, scanned}."""
    prompt = clean_prompt(prompt)
    cur = db.get(DataFile, current_file_id) if current_file_id else None
    if cur is not None and cur.org_id != org_id:
        cur = None
    cur_cols, cur_rows, cur_roles = [], [], {}
    if cur is not None:
        try:
            cur_cols, cur_rows = read_table(cur.path, cur.kind)
            cur_roles = infer_roles(cur_cols, cur_rows)
        except Exception:
            cur_cols = list(cur.columns or [])
    cur_norm = {_norm(c): c for c in cur_cols}
    ptoks = tokens(prompt)
    # words the user added beyond what Jerry derived from the current file: what they actually want to find
    intent = ptoks - tokens(cur.name if cur else "") - {t for c in cur_cols for t in tokens(c)}

    q = select(DataFile).where(DataFile.org_id == org_id).order_by(DataFile.created_at.desc())
    others = [f for f in db.scalars(q) if f.id != current_file_id][:MAX_FILES_SCANNED]
    results = []
    for f in others:
        try:
            cols, rows = read_table(f.path, f.kind)
        except Exception:
            continue  # an unreadable file is simply not recommended
        reasons: list[str] = []
        score = 0.0

        shared = [cur_norm[_norm(c)] for c in cols if _norm(c) in cur_norm]
        if shared and cur_cols:
            score += 0.25 * min(1.0, len(shared) / max(1, min(len(cols), len(cur_cols))))
            reasons.append("Shares columns: " + ", ".join(shared[:4]) + ("…" if len(shared) > 4 else ""))

        roles = infer_roles(cols, rows)
        shared_roles = [r for r in roles if r in cur_roles]
        if shared_roles:
            score += 0.10 * min(1.0, len(shared_roles) / max(1, min(len(roles), len(cur_roles)) or 1))
            reasons.append("Both have " + ", ".join(r.replace("_", " ") for r in shared_roles[:3]) + " data")

        if ptoks:
            hay = _haystack(f.name, cols, rows)
            hit = ptoks & hay
            if hit:
                score += 0.25 * len(hit) / len(ptoks)
                if intent:
                    score += 0.30 * len(intent & hay) / len(intent)
                reasons.append("Matches your search: " + ", ".join(sorted(hit, key=lambda t: (t not in intent, t))[:5]))

        overlap, overlap_col = 0, None
        for c in cols:
            nc = _norm(c)
            if nc in cur_norm:
                n = len(_values(rows, c) & _values(cur_rows, cur_norm[nc]))
                if n > overlap:
                    overlap, overlap_col = n, cur_norm[nc]
        if overlap:
            score += 0.10 * min(1.0, overlap / 5)
            reasons.append(f"{overlap} value{'s' if overlap != 1 else ''} in common in {overlap_col}")

        if score < MIN_SCORE:
            continue
        results.append({
            "id": f.id, "name": f.name, "kind": f.kind, "row_count": f.row_count, "column_count": len(cols),
            "version": f.version or 1, "score": round(min(score, 1.0) * 100), "reasons": reasons,
            "columns": cols[:8], "sample": [{c: r.get(c, "") for c in cols[:8]} for r in rows[:3]],
            "_created": f.created_at.timestamp() if f.created_at else 0,
        })
    results.sort(key=lambda r: (-r["score"], -r["_created"]))
    for r in results:
        r.pop("_created", None)
    return {"prompt": prompt, "results": results[:k], "scanned": len(others)}
