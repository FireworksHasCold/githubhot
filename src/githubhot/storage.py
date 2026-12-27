"""Beijing business dates, weekly/daily aggregation, and atomic JSON persistence."""
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
LOG = logging.getLogger(__name__)


def now():
    return datetime.now(BEIJING)


def iso_week_id(day_value):
    day = date.fromisoformat(day_value) if isinstance(day_value, str) else day_value
    iso = day.isocalendar()
    return f'{iso.year}-W{iso.week:02d}'


def week_date_range(end_date_value, days=7):
    end_day = date.fromisoformat(end_date_value) if isinstance(end_date_value, str) else end_date_value
    start_day = end_day - timedelta(days=max(days - 1, 0))
    return f'{start_day.month:02d}/{start_day.day:02d}–{end_day.month:02d}/{end_day.day:02d}'


def load_recent_history(output_dir, target_date, cooldown_days=7):
    """Read prior daily archives only; gaps between existing archive dates are allowed."""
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


def load_daily_window(output_dir, end_date, days=7):
    """Aggregate recent daily snapshots into per-repo 7-day presence and star momentum."""
    folder = Path(output_dir) / 'daily'
    if days <= 0 or not folder.is_dir():
        return {}
    end_day = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
    start_day = end_day - timedelta(days=days - 1)
    summary = {}
    for path in sorted(folder.glob('*.json')):
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', path.stem):
            continue
        try:
            day = date.fromisoformat(path.stem)
            if not start_day <= day <= end_day:
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            seen_today = set()
            for key in ('overall_top5', 'focus_top5', 'repeating_hot'):
                for item in data.get(key, []):
                    if not isinstance(item, dict) or not isinstance(item.get('full_name'), str):
                        continue
                    name = item['full_name']
                    entry = summary.setdefault(name, {
                        'full_name': name,
                        'owner': item.get('owner') or name.split('/', 1)[0],
                        'name': item.get('name') or name.split('/', 1)[-1],
                        'url': item.get('url') or f'https://github.com/{name}',
                        'description_raw': item.get('description_raw', ''),
                        'language': item.get('language', ''),
                        'stars_total': int(item.get('stars_total') or 0),
                        'forks': int(item.get('forks') or 0),
                        'stars_today': int(item.get('stars_today') or 0),
                        'stars_week': 0,
                        'topics': list(item.get('topics') or []),
                        'days_on_trending': 0,
                        'daily_stars_sum': 0,
                        'max_daily_stars': 0,
                    })
                    if item.get('description_raw'):
                        entry['description_raw'] = item['description_raw']
                    if item.get('language'):
                        entry['language'] = item['language']
                    if item.get('topics'):
                        entry['topics'] = list(item['topics'])
                    entry['stars_total'] = max(entry['stars_total'], int(item.get('stars_total') or 0))
                    entry['forks'] = max(entry['forks'], int(item.get('forks') or 0))
                    today_stars = int(item.get('stars_today') or 0)
                    if name not in seen_today:
                        seen_today.add(name)
                        entry['days_on_trending'] += 1
                        entry['daily_stars_sum'] += today_stars
                        entry['max_daily_stars'] = max(entry['max_daily_stars'], today_stars)
                        entry['stars_today'] = today_stars
        except (ValueError, OSError, TypeError, AttributeError) as exc:
            LOG.warning('跳过损坏日榜快照 %s：%s', path.name, exc)
    return summary


def load_weekly_history(output_dir, target_week, cooldown_weeks=4):
    """Read prior weekly digests (< target_week) to drive smart repeat control."""
    folder = Path(output_dir) / 'weekly'
    empty = {
        'last_week_overall': set(),
        'consecutive_weeks': {},
        'recent_overall': set(),
        'recent_all': set(),
        'recommend_counts': {},
    }
    if cooldown_weeks <= 0 or not folder.is_dir():
        return empty
    entries = []
    for path in folder.glob('*.json'):
        if not re.fullmatch(r'\d{4}-W\d{2}', path.stem):
            continue
        if path.stem >= target_week:
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            overall = {
                item['full_name'] for item in data.get('overall_top5', [])
                if isinstance(item, dict) and isinstance(item.get('full_name'), str)
            }
            focus = {
                item['full_name'] for item in data.get('focus_top5', [])
                if isinstance(item, dict) and isinstance(item.get('full_name'), str)
            }
            entries.append((path.stem, overall, focus))
        except (ValueError, OSError, TypeError, AttributeError) as exc:
            LOG.warning('跳过损坏周报历史 %s：%s', path.name, exc)
    entries.sort(key=lambda row: row[0], reverse=True)
    window = entries[:cooldown_weeks]
    if not window:
        return empty

    last_week_overall = window[0][1]
    recent_overall = set()
    recent_all = set()
    recommend_counts = {}
    for _, overall, focus in window:
        recent_overall.update(overall)
        recent_all.update(overall | focus)
        for name in overall:
            recommend_counts[name] = recommend_counts.get(name, 0) + 1

    consecutive_weeks = {}
    active = None
    for _, overall, _ in window:
        active = overall if active is None else (active & overall)
        for name in active:
            consecutive_weeks[name] = consecutive_weeks.get(name, 0) + 1

    return {
        'last_week_overall': last_week_overall,
        'consecutive_weeks': consecutive_weeks,
        'recent_overall': recent_overall,
        'recent_all': recent_all,
        'recommend_counts': recommend_counts,
    }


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
    rows[data['date']] = dict(
        date=data['date'],
        overall_top1=top.get('full_name', ''),
        top1_stars_today=top.get('stars_today', 0),
        focus_in_overall=data['stats']['focus_in_overall'],
        file=f"daily/{data['date']}.json",
    )
    dates = sorted(rows.values(), key=lambda r: r['date'], reverse=True)
    write_json(root / 'daily' / (data['date'] + '.json'), data)
    latest = data if data['date'] == dates[0]['date'] else json.loads((root / dates[0]['file']).read_text(encoding='utf-8'))
    write_json(root / 'latest.json', latest)
    write_json(index_path, dict(latest_date=dates[0]['date'], updated_at=now().isoformat(), dates=dates))


def save_weekly(data, output_dir):
    root = Path(output_dir) / 'weekly'
    index_path = root / 'index.json'
    index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else {'weeks': []}
    rows = {row['week']: row for row in index.get('weeks', [])}
    top = data['overall_top5'][0] if data['overall_top5'] else {}
    rows[data['week']] = dict(
        week=data['week'],
        date=data['date'],
        date_range=data['date_range'],
        overall_top1=top.get('full_name', ''),
        top1_stars_week=int(top.get('stars_week') or top.get('stars_today') or 0),
        return_count=data['stats'].get('return_count', 0),
        file=f"weekly/{data['week']}.json",
    )
    weeks = sorted(rows.values(), key=lambda r: r['week'], reverse=True)
    write_json(root / (data['week'] + '.json'), data)
    latest_path = Path(output_dir) / weeks[0]['file']
    latest = data if data['week'] == weeks[0]['week'] else json.loads(latest_path.read_text(encoding='utf-8'))
    write_json(root / 'latest.json', latest)
    write_json(index_path, dict(latest_week=weeks[0]['week'], updated_at=now().isoformat(), weeks=weeks))
