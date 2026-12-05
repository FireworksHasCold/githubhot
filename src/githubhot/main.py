"""Daily collection CLI orchestration."""
import argparse
import logging
from datetime import date
from .config import Config
from .fetcher import Fetcher
from .classifier import classify
from .summarizer import summarize
from .notifier import notify
from .storage import now, save, load_recent_history

LOG = logging.getLogger(__name__)


def main(argv=None):
    parser = argparse.ArgumentParser(description='GitHub 每日热榜（零依赖）')
    parser.add_argument('--date', type=lambda value: date.fromisoformat(value).isoformat())
    parser.add_argument('--output-dir', default='docs/data')
    for flag in ('dry-run', 'no-push', 'no-translate', 'strict-push'): parser.add_argument('--' + flag, action='store_true')
    parser.add_argument('--site-url')
    parser.add_argument('--cooldown-days', type=int)
    args = parser.parse_args(argv)
    if args.cooldown_days is not None and args.cooldown_days < 0:
        parser.error('--cooldown-days 必须为非负整数')
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    config = Config.from_env()
    if args.site_url is not None: config.site_url = args.site_url
    if args.cooldown_days is not None: config.cooldown_days = args.cooldown_days
    config.disable_auto_translate |= args.no_translate
    target_date = args.date or now().date().isoformat()
    try:
        fetcher = Fetcher(config)
        pool, source = fetcher.fetch()
        pool_size = len(pool)
        if config.github_token: fetcher.enrich(pool)
        for item in pool: classify(item)
        pool.sort(key=lambda p: -p['stars_today'])
        recent, streaks = load_recent_history(args.output_dir, target_date, config.cooldown_days)
        filtered_recent_count = sum(p['full_name'] in recent for p in pool)
        repeating_hot = [dict(full_name=p['full_name'], url=p['url'], stars_today=p['stars_today'],
                              stars_total=p['stars_total'], categories=p['categories'],
                              streak_days=max(streaks.get(p['full_name'], 1), 1) + 1)
                         for p in pool if p['full_name'] in recent][:5]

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
                if len(target) >= 5: break

        overall = []
        append_unique(overall, pool, recent)
        if len(overall) < 5:
            append_unique(overall, fetcher.search(focus=False), recent)
        if len(overall) < 5:
            # Last-resort continuity when Search is unavailable; repeats are explicit in the hint.
            append_unique(overall, pool, set())
        overall_names = {p['full_name'] for p in overall}
        focus = []
        append_unique(focus, pool, recent | overall_names, focus_only=True)
        if len(focus) < 5:
            append_unique(focus, fetcher.search(focus=True), recent | overall_names, focus_only=True)
        selected = {p['full_name']: p for p in overall + focus}
        if not config.github_token: fetcher.enrich(list(selected.values()))
        for item in selected.values(): classify(item)
        # Enrichment may disprove an initial focus match. Do not reintroduce overall or cooled projects.
        focus = [p for p in focus if p['focus_match']]
        selected = {p['full_name']: p for p in overall + focus}
        fetcher.fill_missing_descriptions(selected.values())
        for item in selected.values():
            summarize(item, config)
            item.pop('_readme', None)
        untranslated = sum(p['summary_mode'] == 'fallback' for p in selected.values())
        if untranslated:
            LOG.info('%s 个项目未生成中文摘要，使用仓库原文或 README 简介', untranslated)
        def ranked(items): return [dict(item, rank=i) for i, item in enumerate(items, 1)]
        modes = {p['summary_mode'] for p in selected.values()}
        data = dict(date=target_date, generated_at=now().isoformat(), source=source,
                    summary_mode=next(iter(modes)) if len(modes) == 1 else 'mixed',
                    stats=dict(trending_pool_size=pool_size, overall_count=len(overall), focus_count=len(focus),
                               focus_in_overall=sum(bool(p['focus_match']) for p in overall),
                               cooldown_days=config.cooldown_days, filtered_recent_count=filtered_recent_count,
                               repeating_hot_count=len(repeating_hot)),
                    overall_top5=ranked(overall), focus_top5=ranked(focus), repeating_hot=repeating_hot)
        save(data, args.output_dir)
        LOG.info('已保存 %s：候选 %s，全站 %s，精选 %s', data['date'], pool_size, len(overall), len(focus))
    except Exception as exc:
        LOG.error('采集或保存失败：%s', exc)
        return 1
    if not args.no_push:
        results = notify(data, config, args.dry_run)
        if results and not any(results.values()):
            LOG.warning('所有已配置推送通道均失败；网页数据已保存')
            if args.strict_push: return 2
    return 0
