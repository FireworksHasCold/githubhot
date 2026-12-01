"""Beijing business dates and atomic JSON persistence."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))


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
