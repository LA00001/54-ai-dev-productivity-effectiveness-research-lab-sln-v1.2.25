from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def evidence_index(root: Path) -> dict:
    index_path = root / 'evidence' / 'index.json'
    payload = json.loads(index_path.read_text(encoding='utf-8'))
    checked = []
    for item in payload.get('artifacts', []):
        path = (root / 'evidence' / item['path']).resolve()
        evidence_root = (root / 'evidence').resolve()
        safe = path == evidence_root or evidence_root in path.parents
        exists = safe and path.exists() and path.is_file()
        actual = _sha256(path) if exists else None
        expected = item.get('sha256')
        integrity_ok = bool(exists and expected and actual == expected)
        row = dict(item)
        row.update({
            'exists': exists,
            'actual_sha256': actual,
            'integrity_ok': integrity_ok,
            'url': '/evidence/' + quote(item['path']),
        })
        checked.append(row)
    payload['artifacts'] = checked
    payload['verified_at'] = datetime.now(timezone.utc).isoformat()
    payload['integrity_ok'] = bool(checked) and all(x['integrity_ok'] for x in checked)
    return payload


def acceptance_state(root: Path, version: str) -> dict:
    spec = json.loads((root / 'data' / 'acceptance_levels.json').read_text(encoding='utf-8'))
    idx = evidence_index(root)
    by_level: dict[int, list[dict]] = {}
    for item in idx['artifacts']:
        by_level.setdefault(int(item['level']), []).append(item)

    levels = []
    contiguous = True
    next_gate = None
    for row in spec['levels']:
        level = int(row['level'])
        artifacts = by_level.get(level, [])
        integrity = bool(artifacts) and all(a['integrity_ok'] for a in artifacts)
        declared = str(row.get('declared_status', '')).upper()
        closed = declared == 'VALIDATED' and integrity
        sequence_unlocked = contiguous
        if not closed and next_gate is None:
            next_gate = level
        if not closed:
            contiguous = False
        state = dict(row)
        if closed:
            computed = 'CLOSED'
        elif sequence_unlocked:
            computed = declared or 'IN_PROGRESS'
        else:
            computed = f'BLOCKED_BY_LEVEL_{next_gate}' if next_gate else 'LOCKED'
        state.update({
            'closed': closed,
            'sequence_unlocked': sequence_unlocked,
            'evidence_count': len(artifacts),
            'evidence_integrity_ok': integrity,
            'evidence': artifacts,
            'computed_status': computed,
        })
        levels.append(state)

    closed_count = sum(1 for x in levels if x['closed'])
    return {
        'title': spec['title'],
        'subtitle': spec['subtitle'],
        'policy': spec['policy'],
        'version': version,
        'checked_at': datetime.now(timezone.utc).isoformat(),
        'closed_count': closed_count,
        'total_levels': len(levels),
        'next_gate': next_gate,
        'all_closed': closed_count == len(levels),
        'evidence_integrity_ok': idx['integrity_ok'],
        'levels': levels,
    }
