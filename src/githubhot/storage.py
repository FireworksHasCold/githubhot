"""Beijing business dates and atomic JSON persistence."""
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
LOG = logging.getLogger(__name__)


def load_recent_history(output_dir, target_date, cooldown_days=7):
    """Read prior archives only; gaps between existing archive dates are allowed."""
    folder = Path(output_dir) / 'daily'
    if cooldown_days <= 0 or not folder.is_dir():
        return set(), {}
    target = date.fromisoformat(target_date) if isinstance(target_date, str) else target_date
    history = []
    recent_pushed = set()
    for path in folder.glob('*.json'):
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', path.stem):
            continue
        try:
            day = date.fromisoformat(path.stem)
            if not target - timedelta(days=cooldown_days) <= day < target:
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            groups = []
            for key in ('overall_top5', 'focus_top5', 'repeating_hot'):
                items = data.get(key, [])
                if not isinstance(items, list):
                    raise ValueError(f'{key} must be an array')
                groups.append({item['full_name'] for item in items
                               if isinstance(item, dict) and isinstance(item.get('full_name'), str)})
            recent_pushed.update(groups[0] | groups[1])
            history.append((day, set.union(*groups)))
        except (ValueError, OSError, TypeError, AttributeError) as exc:
            LOG.warning('跳过损坏历史文件 %s：%s', path.name, exc)
    streaks = {}
    active = None
    for _, names in sorted(history, reverse=True):
        active = names if active is None else active & names
        for name in active:
            streaks[name] = streaks.get(name, 0) + 1
    return recent_pushed, streaks


def now():
    return datetime.now(BEIJING)


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def save(data, output_dir):
    root = Path(output_dir)
    index_path = root / 'index.json'
    index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else {'dates': []}
    rows = {row['date']: row for row in index.get('dates', [])}
    top = data['overall_top5'][0] if data['overall_top5'] else {}
    rows[data['date']] = dict(date=data['date'], overall_top1=top.get('full_name', ''),
                              top1_stars_today=top.get('stars_today', 0), focus_in_overall=data['stats']['focus_in_overall'],
                              file=f"daily/{data['date']}.json")
    dates = sorted(rows.values(), key=lambda r: r['date'], reverse=True)
    write_json(root / 'daily' / (data['date'] + '.json'), data)
    latest = data if data['date'] == dates[0]['date'] else json.loads((root / dates[0]['file']).read_text(encoding='utf-8'))
    write_json(root / 'latest.json', latest)
    write_json(index_path, dict(latest_date=dates[0]['date'], updated_at=now().isoformat(), dates=dates))
