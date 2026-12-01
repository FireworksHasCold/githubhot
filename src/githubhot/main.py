"""Daily collection CLI orchestration."""
import argparse
import logging
from datetime import date
from .config import Config
from .fetcher import Fetcher
from .classifier import classify, boards
from .summarizer import summarize
from .notifier import notify
from .storage import now, save

LOG = logging.getLogger(__name__)


def main(argv=None):
    parser = argparse.ArgumentParser(description='GitHub 每日热榜（零依赖）')
    parser.add_argument('--date', type=lambda value: date.fromisoformat(value).isoformat())
    parser.add_argument('--output-dir', default='docs/data')
    for flag in ('dry-run', 'no-push', 'no-translate', 'strict-push'): parser.add_argument('--' + flag, action='store_true')
    parser.add_argument('--site-url')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    config = Config.from_env()
    if args.site_url is not None: config.site_url = args.site_url
    config.disable_auto_translate |= args.no_translate
    try:
        fetcher = Fetcher(config)
        pool, source = fetcher.fetch()
        pool_size = len(pool)
        if config.github_token: fetcher.enrich(pool)
        for item in pool: classify(item)
        overall, focus = boards(pool)
        if len(focus) < 5:
            known = {p['full_name'] for p in pool}
            for item in fetcher.search(focus=True):
                if item['full_name'] not in known and classify(item)['focus_match']:
                    focus.append(item)
                    known.add(item['full_name'])
                    if len(focus) == 5: break
        selected = {p['full_name']: p for p in overall + focus}
        if not config.github_token: fetcher.enrich(list(selected.values()))
        # Reclassify enriched selected projects; overall order remains objective.
        for item in selected.values(): classify(item)
        final_candidates = {p['full_name']: p for p in pool + focus}
        focus = sorted((p for p in final_candidates.values() if p['focus_match']),
                       key=lambda p: -p['stars_today'])[:5]
        selected = {p['full_name']: p for p in overall + focus}
        for item in selected.values():
            summarize(item, config)
            item.pop('_readme', None)
        def ranked(items): return [dict(item, rank=i) for i, item in enumerate(items, 1)]
        modes = {p['summary_mode'] for p in selected.values()}
        data = dict(date=args.date or now().date().isoformat(), generated_at=now().isoformat(), source=source,
                    summary_mode=next(iter(modes)) if len(modes) == 1 else 'mixed',
                    stats=dict(trending_pool_size=pool_size, overall_count=len(overall), focus_count=len(focus),
                               focus_in_overall=sum(bool(p['focus_match']) for p in overall)),
                    overall_top5=ranked(overall), focus_top5=ranked(focus))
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
