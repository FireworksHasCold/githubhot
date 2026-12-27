"""Domain classification, low-signal filtering, and weekly/daily board selection."""
import re

RULES = [
    ('AI 应用', r'\b(ai|llm|llms|chatbot|rag|gpt|copilot|agentic|agents?|artificial intelligence|machine learning|diffusion|mcp|claude|codex|openai|anthropic|gemini|deepseek|vllm|ollama|generative ui|prompt)\b|人工智能|大模型|智能体'),
    ('效率工具', r'\b(productivity|automation|workflow|launcher|note-taking|notetaking|clipboard|assistant|downloader|time.tracking|task.management|task.manager|process.manager|system.monitor|cli.tool|plugins?|tui|terminal|desktop app|sandbox|skills|browser|crawl|scrap)\b|效率|自动化|笔记|剪贴板|下载器|插件|工作流|任务管理器|系统监控'),
    ('安全运维', r'\b(security|vulnerability|pentest|monitoring|observability|red.team|hacking|secrets|sre)\b|安全|漏洞|运维'),
    ('数据工程', r'\b(database|etl|analytics|data.pipeline|data.engineering|sql|operations research)\b|数据库|数据分析|运筹'),
    ('学习资源', r'\b(awesome|tutorial|course|learning.resources|interview|cheatsheet)\b|教程|学习资料'),
    ('前端界面', r'\b(ui|ux|frontend|css|react|vue|design.system|three\.js|3d|transition|motion|diagram)\b|前端|界面|动效'),
    ('基础设施', r'\b(infrastructure|kubernetes|docker|distributed|server|network|runtime|vpn|engine)\b|基础设施|沙箱|引擎'),
    ('开发框架', r'\b(framework|sdk|library|compiler|harness|specification)\b|框架|开发库'),
]

LOW_QUALITY_PATTERNS = re.compile(
    r'奇怪的视频|video.?museum|funny.?videos?|meme.?collection|表情包|壁纸合集|wallpapers?|'
    r'美女|福利合集|抽奖|签到脚本|每日打卡|小说合集|电子书合集',
    re.I,
)


def classify(item):
    text = ' '.join([item['full_name'], item.get('description_raw', ''), *item.get('topics', [])]).lower()
    matches = [label for label, pattern in RULES if re.search(pattern, text, re.I)]
    # Resource collections about AI are resources, not runnable AI applications.
    if '学习资源' in matches and re.search(r'\b(awesome|list of|collection of|tutorial|course)\b', text):
        matches = [x for x in matches if x not in ('AI 应用', '效率工具')]
    item.update(
        categories=(matches or ['开源项目'])[:2],
        is_ai_app='AI 应用' in matches,
        is_efficiency_tool='效率工具' in matches,
        focus_match=bool(set(matches) & {'AI 应用', '效率工具'}),
    )
    return item


def is_low_quality(item):
    """Filter out obvious non-technical / meme / empty collection repositories from weekly picks."""
    text = ' '.join([item.get('full_name', ''), item.get('description_raw', ''), *item.get('topics', [])])
    if LOW_QUALITY_PATTERNS.search(text):
        return True
    # Pure resource/awesome lists without code language and low substance are deprioritized.
    desc = (item.get('description_raw') or '').strip()
    lang = (item.get('language') or '').strip()
    stars_total = int(item.get('stars_total') or 0)
    if not lang and not desc and stars_total < 300:
        return True
    return False


def weekly_score(item):
    """Composite weekly momentum score combining weekly stars, consistency, and user focus."""
    stars_week = int(item.get('stars_week') or 0)
    daily_sum = int(item.get('daily_stars_sum') or 0)
    base = stars_week if stars_week > 0 else max(daily_sum, int(item.get('stars_today') or 0))
    if base <= 0:
        base = min(int(item.get('stars_total') or 0) * 0.15, 1200)
    days_seen = min(int(item.get('days_on_trending') or 0), 7)
    score = base * (1.0 + days_seen * 0.08)
    if item.get('focus_match'):
        score *= 1.12
    return round(score, 2)


def boards(items, recent_pushed=()):
    ordered = sorted(items, key=lambda p: -p['stars_today'])
    fresh = [p for p in ordered if p['full_name'] not in recent_pushed]
    overall = fresh[:5]
    names = {p['full_name'] for p in overall}
    return overall, [p for p in fresh if p['focus_match'] and p['full_name'] not in names][:5]


def select_weekly_boards(candidates, weekly_history, max_returns=2):
    """Select weekly Top 5 with controlled return slots for breakout repeats, plus disjoint focus Top 5."""
    last_week_overall = weekly_history.get('last_week_overall', set())
    consecutive_weeks = weekly_history.get('consecutive_weeks', {})
    recent_overall = weekly_history.get('recent_overall', set())
    recent_all = weekly_history.get('recent_all', set())
    recommend_counts = weekly_history.get('recommend_counts', {})

    filtered = [classify(dict(item)) for item in candidates if not is_low_quality(item)]
    for item in filtered:
        item['weekly_score'] = weekly_score(item)
    ordered = sorted(filtered, key=lambda p: (-p['weekly_score'], -int(p.get('stars_week') or 0), -int(p.get('stars_total') or 0)))

    top_return_eligible_names = {p['full_name'] for p in ordered[:6]}
    overall = []
    skipped_saturated = []
    returns_used = 0
    seen_overall = set()

    for item in ordered:
        name = item['full_name']
        if name in seen_overall:
            continue
        consec = consecutive_weeks.get(name, 0)
        if consec >= 2:
            if len(skipped_saturated) < 5:
                skipped_saturated.append(dict(
                    full_name=name,
                    url=item['url'],
                    stars_week=int(item.get('stars_week') or item.get('daily_stars_sum') or 0),
                    stars_today=int(item.get('stars_today') or 0),
                    stars_total=int(item.get('stars_total') or 0),
                    categories=item['categories'],
                    streak_weeks=consec,
                ))
            continue

        if name in recent_overall:
            # Allow controlled return for last week's mega-hit if still strongly trending this week.
            still_hot = (
                name in top_return_eligible_names
                or int(item.get('stars_week') or 0) >= 1000
                or int(item.get('days_on_trending') or 0) >= 3
            )
            if name in last_week_overall and still_hot and returns_used < max_returns:
                count = recommend_counts.get(name, 1) + 1
                item['is_return'] = True
                item['recommend_count'] = count
                item['return_note'] = f'持续火爆 · 第 {count} 次推荐（上周错过必看）'
                overall.append(item)
                seen_overall.add(name)
                returns_used += 1
            elif len(skipped_saturated) < 5 and name in last_week_overall:
                skipped_saturated.append(dict(
                    full_name=name,
                    url=item['url'],
                    stars_week=int(item.get('stars_week') or item.get('daily_stars_sum') or 0),
                    stars_today=int(item.get('stars_today') or 0),
                    stars_total=int(item.get('stars_total') or 0),
                    categories=item['categories'],
                    streak_weeks=max(consec, 1),
                ))
            if len(overall) >= 5:
                break
            continue

        item['is_return'] = False
        item['recommend_count'] = 1
        item['return_note'] = ''
        overall.append(item)
        seen_overall.add(name)
        if len(overall) >= 5:
            break

    # If the pool is small and still < 5, backfill from non-selected items while avoiding saturated repeats first.
    if len(overall) < 5:
        for allow_saturated in (False, True):
            for item in ordered:
                name = item['full_name']
                if name in seen_overall:
                    continue
                if not allow_saturated and consecutive_weeks.get(name, 0) >= 2:
                    continue
                prev = recommend_counts.get(name, 0)
                item['is_return'] = prev > 0
                item['recommend_count'] = prev + 1
                item['return_note'] = f'持续火爆 · 第 {prev + 1} 次推荐' if prev > 0 else ''
                overall.append(item)
                seen_overall.add(name)
                if len(overall) >= 5:
                    break
            if len(overall) >= 5:
                break

    # Build disjoint AI & Efficiency focus Top 5 (strictly excluding overall and recent_all first).
    focus = []
    seen_focus = set()
    for item in ordered:
        name = item['full_name']
        if name in seen_overall or name in seen_focus or name in recent_all:
            continue
        if not item['focus_match']:
            continue
        item['is_return'] = False
        item['recommend_count'] = 1
        item['return_note'] = ''
        focus.append(item)
        seen_focus.add(name)
        if len(focus) >= 5:
            break

    return overall, focus, skipped_saturated
