"""Daily snapshot and weekly curated digest CLI orchestration."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import logging
from datetime import date
from .config import Config
from .fetcher import Fetcher
from .classifier import classify, is_low_quality, select_weekly_boards
from .summarizer import summarize
from .notifier import notify
from .storage import (
    iso_week_id,
    load_daily_window,
    load_recent_history,
    load_weekly_history,
    now,
    save,
    save_weekly,
    week_date_range,
)

LOG = logging.getLogger(__name__)


def _strip_internal_fields(item):
    for key in list(item.keys()):
        if key.startswith('_'):
            item.pop(key, None)


def _merge_weekly_candidates(weekly_pool, daily_window):
    merged = {}
    for item in weekly_pool:
        name = item['full_name']
        entry = dict(item)
        snap = daily_window.get(name, {})
        entry['days_on_trending'] = int(snap.get('days_on_trending', 0))
        entry['daily_stars_sum'] = int(snap.get('daily_stars_sum', 0))
        entry['max_daily_stars'] = int(snap.get('max_daily_stars', 0))
        if not entry.get('topics') and snap.get('topics'):
            entry['topics'] = list(snap['topics'])
        if not entry.get('description_raw') and snap.get('description_raw'):
            entry['description_raw'] = snap['description_raw']
        entry['stars_total'] = max(int(entry.get('stars_total') or 0), int(snap.get('stars_total') or 0))
        merged[name] = entry

    for name, snap in daily_window.items():
        if name in merged:
            continue
        # Only pull in strong daily-window performers that appeared across multiple days or surged strongly.
        if snap.get('days_on_trending', 0) >= 2 or snap.get('max_daily_stars', 0) >= 350:
            merged[name] = dict(snap)
    return list(merged.values())


def _run_daily(args, config, target_date):
    fetcher = Fetcher(config)
    pool, source = fetcher.fetch(since='daily')
    pool_size = len(pool)
    if config.github_token:
        fetcher.enrich(pool)
    for item in pool:
        classify(item)
    pool.sort(key=lambda p: -p['stars_today'])
    recent, streaks = load_recent_history(args.output_dir, target_date, config.cooldown_days)
    filtered_recent_count = sum(p['full_name'] in recent for p in pool)
    repeating_hot = [
        dict(
            full_name=p['full_name'],
            url=p['url'],
            stars_today=p['stars_today'],
            stars_total=p['stars_total'],
            categories=p['categories'],
            streak_days=max(streaks.get(p['full_name'], 1), 1) + 1,
        )
        for p in pool if p['full_name'] in recent
    ][:5]

    def append_unique(target, candidates, excluded, focus_only=False):
        names = {p['full_name'] for p in target}
        for item in candidates:
            name = item['full_name']
            if name in excluded or name in names:
                continue
            if focus_only and not classify(item)['focus_match']:
                continue
            classify(item)
            target.append(item)
            names.add(name)
            if len(target) >= 5:
                break

    overall = []
    append_unique(overall, pool, recent)
    if len(overall) < 5:
        append_unique(overall, fetcher.search(focus=False), recent)
    if len(overall) < 5:
        append_unique(overall, pool, set())
    overall_names = {p['full_name'] for p in overall}
    focus = []
    append_unique(focus, pool, recent | overall_names, focus_only=True)
    if len(focus) < 5:
        append_unique(focus, fetcher.search(focus=True), recent | overall_names, focus_only=True)
    selected = {p['full_name']: p for p in overall + focus}
    if not config.github_token:
        fetcher.enrich(list(selected.values()))
    for item in selected.values():
        classify(item)
    focus = [p for p in focus if p['focus_match']]
    selected = {p['full_name']: p for p in overall + focus}
    fetcher.fill_missing_descriptions(selected.values())
    for item in selected.values():
        summarize(item, config, edition='daily')
        _strip_internal_fields(item)
    untranslated = sum(p['summary_mode'] == 'fallback' for p in selected.values())
    if untranslated:
        LOG.info('%s 个项目未生成中文摘要，使用仓库原文或 README 简介', untranslated)

    def ranked(items):
        return [dict(item, rank=i) for i, item in enumerate(items, 1)]

    modes = {p['summary_mode'] for p in selected.values()}
    data = dict(
        edition='daily',
        date=target_date,
        generated_at=now().isoformat(),
        source=source,
        summary_mode=next(iter(modes)) if len(modes) == 1 else 'mixed',
        stats=dict(
            trending_pool_size=pool_size,
            overall_count=len(overall),
            focus_count=len(focus),
            focus_in_overall=sum(bool(p['focus_match']) for p in overall),
            cooldown_days=config.cooldown_days,
            filtered_recent_count=filtered_recent_count,
            repeating_hot_count=len(repeating_hot),
        ),
        overall_top5=ranked(overall),
        focus_top5=ranked(focus),
        repeating_hot=repeating_hot,
    )
    save(data, args.output_dir)
    LOG.info('已保存日榜 %s：候选 %s，全站 %s，精选 %s', data['date'], pool_size, len(overall), len(focus))
    return data


def _run_weekly(args, config, target_date):
    target_week = args.week or iso_week_id(target_date)
    fetcher = Fetcher(config)
    weekly_pool, source = fetcher.fetch(since='weekly')
    daily_window = load_daily_window(args.output_dir, target_date, days=7)
    candidates = _merge_weekly_candidates(weekly_pool, daily_window)
    pool_size = len(candidates)

    if config.github_token:
        fetcher.enrich(candidates)

    weekly_history = load_weekly_history(args.output_dir, target_week, config.weekly_cooldown_weeks)
    overall, focus, skipped_saturated = select_weekly_boards(
        candidates,
        weekly_history,
        max_returns=config.weekly_max_returns,
    )

    # Backfill focus_top5 from high-velocity recent AI/efficiency projects if < 5.
    if len(focus) < 5:
        excluded = {p['full_name'] for p in overall + focus} | weekly_history.get('recent_all', set())
        for item in fetcher.search(focus=True, days=14):
            name = item['full_name']
            if name in excluded or is_low_quality(item):
                continue
            classify(item)
            if not item['focus_match']:
                continue
            item['is_return'] = False
            item['recommend_count'] = 1
            item['return_note'] = ''
            focus.append(item)
            excluded.add(name)
            if len(focus) >= 5:
                break

    selected = {p['full_name']: p for p in overall + focus}
    if not config.github_token:
        fetcher.enrich(list(selected.values()))
    for item in selected.values():
        classify(item)
    focus = [p for p in focus if p['focus_match']]
    selected = {p['full_name']: p for p in overall + focus}

    # Always fetch README excerpts & feature bullets for weekly curated picks so summaries are rich and grounded.
    fetcher.enrich_readme_details(list(selected.values()))
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda it: summarize(it, config, edition='weekly'), selected.values()))
    for item in selected.values():
        _strip_internal_fields(item)

    def ranked(items):
        return [dict(item, rank=i) for i, item in enumerate(items, 1)]

    modes = {p['summary_mode'] for p in selected.values()}
    return_count = sum(bool(p.get('is_return')) for p in overall)
    data = dict(
        edition='weekly',
        week=target_week,
        date=target_date,
        date_range=week_date_range(target_date, days=7),
        generated_at=now().isoformat(),
        source=source,
        summary_mode=next(iter(modes)) if len(modes) == 1 else 'mixed',
        stats=dict(
            weekly_pool_size=pool_size,
            daily_window_repos=len(daily_window),
            overall_count=len(overall),
            focus_count=len(focus),
            focus_in_overall=sum(bool(p['focus_match']) for p in overall),
            return_count=return_count,
            max_returns=config.weekly_max_returns,
            skipped_saturated_count=len(skipped_saturated),
        ),
        overall_top5=ranked(overall),
        focus_top5=ranked(focus),
        skipped_saturated=skipped_saturated,
    )
    save_weekly(data, args.output_dir)
    LOG.info(
        '已保存周报 %s (%s)：周候选 %s，主推 %s（含返场 %s），精选 %s，摘要模式 %s',
        data['week'], data['date_range'], pool_size, len(overall), return_count, len(focus), data['summary_mode'],
    )
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description='GitHub 每日热榜与每周精选（零依赖）')
    parser.add_argument('--mode', choices=('daily', 'weekly'), default='daily')
    parser.add_argument('--date', type=lambda value: date.fromisoformat(value).isoformat())
    parser.add_argument('--week')
    parser.add_argument('--output-dir', default='docs/data')
    for flag in ('dry-run', 'no-push', 'no-translate', 'strict-push'):
        parser.add_argument('--' + flag, action='store_true')
    parser.add_argument('--site-url')
    parser.add_argument('--cooldown-days', type=int)
    parser.add_argument('--max-returns', type=int)
    args = parser.parse_args(argv)
    if args.cooldown_days is not None and args.cooldown_days < 0:
        parser.error('--cooldown-days 必须为非负整数')
    if args.max_returns is not None and not (0 <= args.max_returns <= 3):
        parser.error('--max-returns 必须在 0 到 3 之间')
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    config = Config.from_env()
    if args.site_url is not None:
        config.site_url = args.site_url
    if args.cooldown_days is not None:
        config.cooldown_days = args.cooldown_days
    if args.max_returns is not None:
        config.weekly_max_returns = args.max_returns
    config.disable_auto_translate |= args.no_translate
    target_date = args.date or now().date().isoformat()
    try:
        data = _run_weekly(args, config, target_date) if args.mode == 'weekly' else _run_daily(args, config, target_date)
    except Exception as exc:
        LOG.error('采集或保存失败：%s', exc)
        return 1
    if not args.no_push:
        results = notify(data, config, args.dry_run)
        if results and not any(results.values()):
            LOG.warning('所有已配置推送通道均失败；网页数据已保存')
            if args.strict_push:
                return 2
    return 0
