"""Isolated, size-bounded Markdown & Bark notifications for weekly and daily editions."""
import json
import logging
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .summarizer import make_tagline

LOG = logging.getLogger(__name__)


def safe_text(value, limit=120):
    return ' '.join(re.sub(r'[\[\]<>*`#]', '', str(value)).split())[:limit]


def safe_url(value, limit=500):
    if isinstance(value, str) and len(value.encode('utf-8')) <= limit and re.fullmatch(r'https?://[^\s<>()]+', value):
        return value
    return ''


def trim_utf8(text, limit):
    encoded = text.encode('utf-8')
    if len(encoded) <= limit:
        return text
    return encoded[:limit - len('…'.encode('utf-8'))].decode('utf-8', errors='ignore').rstrip() + '…'


def format_total_stars(total):
    num = int(total or 0)
    if num >= 10000:
        return f'{num / 10000:.1f}万'
    return f'{num:,}'


def project_intro(item, limit):
    if item.get('summary_mode') == 'fallback':
        text = item.get('description_raw')
    else:
        text = item.get('zh_tagline') or item.get('description_raw')
    return make_tagline(safe_text(text or '仓库暂无项目简介', 450), limit)


def project_heat(item, edition='daily'):
    if edition == 'weekly':
        stars_week = int(item.get('stars_week') or item.get('daily_stars_sum') or 0)
        total = format_total_stars(item.get('stars_total', 0))
        if stars_week > 0:
            return f'本周 +{stars_week:,} ★（累计 {total}）'
        return f'累计 {total} ★'
    if item.get('source') == 'github_search_fallback':
        return f"累计 {item['stars_total']:,} ★"
    return f"今日 +{item['stars_today']:,} ★"


def _weekly_highlights(item, count=2, max_chars=52, skip_heat_repeat=False):
    out = []
    for raw in (item.get('highlights') or []):
        clean = make_tagline(safe_text(raw, 160), max_chars)
        if not clean:
            continue
        if skip_heat_repeat and clean.startswith(('本周新增', '今日新增', '累计获得')):
            continue
        out.append(clean)
        if len(out) >= count:
            break
    return out


def _render_weekly_markdown(data, site_url, highlight_count=2, highlight_limit=52, include_suitable=True):
    week = data.get('week') or data.get('date', '')
    date_range = data.get('date_range', '')
    header_range = f'（{date_range}）' if date_range else ''
    return_count = int((data.get('stats') or {}).get('return_count', 0))
    subtitle = (
        f'本周严选 Top 5 · 含 {return_count} 个持续火爆返场（怕你上周错过）'
        if return_count > 0
        else '本周严选 Top 5 · 深度速览'
    )
    blocks = [f'## GitHub 每周精选 · {week}{header_range}\n{subtitle}']

    for i, item in enumerate(data.get('overall_top5', []), 1):
        name = safe_text(item['full_name'])
        url = safe_url(item.get('url', ''), 200)
        heading = f'[{name}]({url})' if url else f'**{name}**'
        tags = '、'.join(c for c in ('AI 应用', '效率工具') if c in item.get('categories', []))
        lang = safe_text(item.get('language') or '', 24)
        meta_parts = [project_heat(item, edition='weekly')]
        if tags:
            meta_parts.append(tags)
        if lang:
            meta_parts.append(lang)
        return_badge = f" 🔥第{int(item.get('recommend_count', 2))}次推荐" if item.get('is_return') else ''
        lines = [
            f"{i}. {heading} · {' · '.join(meta_parts)}{return_badge}",
            f"> {project_intro(item, 68)}",
        ]
        highlights = _weekly_highlights(item, count=highlight_count, max_chars=highlight_limit)
        if highlights:
            lines.append('亮点：' + '；'.join(highlights))
        if include_suitable and item.get('suitable_for'):
            lines.append('适合：' + safe_text(item['suitable_for'], 50))
        blocks.append('\n'.join(lines))

    skipped = data.get('skipped_saturated') or []
    if skipped:
        names = '、'.join(safe_text(x.get('full_name', '').split('/')[-1], 32) for x in skipped[:3])
        extra = f' 等{len(skipped)}个' if len(skipped) > 3 else ''
        blocks.append(f'本周休整（已连续推荐 2 周）：{names}{extra}')

    if site := safe_url(site_url):
        blocks.append(f'[打开完整周报（深度介绍 + 额外 5 个 AI/效率精选 + 历史归档）]({site})')

    return '\n\n'.join(blocks)


def build_weekly_message(data, site_url=''):
    """Rich weekly WeCom Markdown digest bounded safely under WeCom's 4096-byte UTF-8 cap."""
    variants = [
        (2, 56, True),
        (2, 42, True),
        (2, 38, False),
        (1, 45, False),
    ]
    for h_count, h_limit, inc_suit in variants:
        msg = _render_weekly_markdown(data, site_url, h_count, h_limit, inc_suit)
        if len(msg.encode('utf-8')) <= 3950:
            return msg
    return msg.encode('utf-8')[:3950].decode('utf-8', errors='ignore')


def build_message(data, site_url=''):
    if data.get('edition') == 'weekly':
        return build_weekly_message(data, site_url)
    stats = data.get('stats', {})
    title = (f"今日新面孔 Top 5（近 {stats['cooldown_days']} 天不重复）"
             if stats.get('cooldown_days', 0) > 0 and stats.get('filtered_recent_count', 0) > 0
             else '全站热度 Top 5')
    blocks = [f"## GitHub 每日热榜 · {data['date']}\n{title}"]
    for i, item in enumerate(data['overall_top5'], 1):
        name = safe_text(item['full_name'])
        url = safe_url(item['url'], 200)
        heading = f'[{name}]({url})' if url else f'**{name}**'
        tags = '、'.join(c for c in ('AI 应用', '效率工具') if c in item['categories'])
        suffix = f' · {tags}' if tags else ''
        blocks.append(f"{i}. {heading} · {project_heat(item)}{suffix}\n{project_intro(item, 75)}")
    if data.get('repeating_hot'):
        blocks.append(repeating_line(data['repeating_hot'], 3))
    if data['source'] == 'github_search_fallback':
        blocks.append('今日增星暂无数据，以上为近 14 天新建高星仓库。')
    if site := safe_url(site_url):
        blocks.append(f'[查看 AI 与效率精选、历史榜单]({site})')
    message = '\n\n'.join(blocks)
    return message.encode('utf-8')[:4000].decode('utf-8', errors='ignore')


def parse_bark(raw):
    value = (raw or '').strip()
    if not value:
        return None, None
    if re.fullmatch(r'[A-Za-z0-9_-]{8,128}', value):
        return 'https://api.day.app/push', value
    match = re.search(r'https?://[^\s"\'<>]+', value)
    parsed = urlparse(match.group(0) if match else value)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return None, None
    segments = [seg for seg in parsed.path.split('/') if seg]
    if not segments:
        return None, None
    return f'{parsed.scheme}://{parsed.netloc}/push', segments[0]


def _render_weekly_bark(data, intro_limit=48, highlight_limit=42, include_highlight=True):
    blocks = []
    for i, item in enumerate(data.get('overall_top5', []), 1):
        short_name = safe_text(item.get('full_name', ''), 46)
        stars_week = int(item.get('stars_week') or item.get('daily_stars_sum') or 0)
        heat = f'本周 +{stars_week:,} ★' if stars_week > 0 else f"累计 {format_total_stars(item.get('stars_total', 0))} ★"
        tag = f" [返场第{int(item.get('recommend_count', 2))}次]" if item.get('is_return') else ''
        lines = [
            f'{i}. {short_name} · {heat}{tag}',
            project_intro(item, intro_limit),
        ]
        if include_highlight:
            hl = _weekly_highlights(item, count=1, max_chars=highlight_limit, skip_heat_repeat=True)
            if hl:
                lines.append('亮点：' + hl[0])
        blocks.append('\n'.join(lines))
    blocks.append('点开阅读完整深度解读 + AI/效率加餐')
    return '\n\n'.join(blocks)


def build_bark_body(data):
    if data.get('edition') == 'weekly':
        for intro_limit, hl_limit, inc_hl in ((50, 44, True), (42, 34, True), (48, 0, False)):
            body = _render_weekly_bark(data, intro_limit, hl_limit, inc_hl)
            if len(body.encode('utf-8')) <= 1480:
                return body
        return body.encode('utf-8')[:1480].decode('utf-8', errors='ignore')

    blocks = []
    for i, item in enumerate(data['overall_top5'], 1):
        name = trim_utf8(safe_text(item['full_name'], 50), 64)
        intro = trim_utf8(project_intro(item, 55), 150)
        blocks.append(f"{i}. {name} · {project_heat(item)}\n{intro}")
    if data.get('repeating_hot'):
        blocks.append(trim_utf8(repeating_line(data['repeating_hot'], 2, bark=True), 130))
    if data['source'] == 'github_search_fallback':
        blocks.append('今日增星暂无数据。')
    blocks.append('点击查看 AI 与效率精选')
    body = '\n\n'.join(blocks)
    return body.encode('utf-8')[:1500].decode('utf-8', errors='ignore')


def repeating_line(items, limit, bark=False):
    entries = []
    for item in items[:limit]:
        name = safe_text(item.get('name') or item['full_name'].split('/')[-1], 40)
        day = int(item.get('streak_days', 2))
        entries.append(f'{name}(第{day}天)' if bark else
                       f"{name}（连霸第{day}天 +{item.get('stars_today', 0):,}）")
    suffix = f' 等{len(items)}个' if len(items) > limit else ''
    return '仍在霸榜：' + '、'.join(entries) + suffix


def post(url, payload):
    with urlopen(Request(url, data=json.dumps(payload).encode('utf-8'),
                         headers={'Content-Type': 'application/json'}), timeout=15) as response:
        return json.load(response)


def check_response(name, response, key, success):
    if response.get(key) != success:
        LOG.warning('%s 推送失败，返回码 %s', name, response.get(key))
        return False
    if name == 'WxPusher' and isinstance(response.get('data'), list):
        failed = [item for item in response['data'] if isinstance(item, dict) and item.get('code') != 1000]
        if failed:
            reasons = '；'.join(str(item.get('status') or item.get('code')) for item in failed)
            LOG.warning('WxPusher 部分或全部接收人投递失败：%s', reasons)
            return len(failed) < len(response['data'])
    return True


def notify(data, config, dry_run=False):
    is_weekly = data.get('edition') == 'weekly'
    message = build_message(data, config.site_url)
    bark_body = build_bark_body(data)
    bark_title = (
        f"GitHub 每周精选 · {data.get('week', data['date'])}"
        if is_weekly
        else f"GitHub 每日热榜 · {data['date']}"
    )
    wx_summary = (
        f"GitHub 每周精选 Top 5 ({data.get('week', data['date'])})"
        if is_weekly
        else f"GitHub 每日热榜 Top 5 ({data['date']})"
    )
    bark_endpoint, bark_key = parse_bark(config.bark_url)
    bark_payload = {
        'device_key': bark_key or '',
        'title': bark_title,
        'body': bark_body,
        'group': 'GitHubHotWeekly' if is_weekly else 'GitHubHotDaily',
    }
    if site := safe_url(config.site_url):
        bark_payload['url'] = site
    if config.bark_url and not bark_endpoint:
        LOG.warning('Bark 地址格式无效，已跳过；请填写 Bark App 复制的链接或设备 Key')
    channels = [
        ('企业微信', bool(config.wecom_webhook_url), config.wecom_webhook_url,
         {'msgtype': 'markdown', 'markdown': {'content': message}}, 'errcode', 0),
        ('WxPusher', bool(config.wxpusher_app_token and config.wxpusher_uids), 'https://wxpusher.zjiecode.com/api/send/message',
         {'appToken': config.wxpusher_app_token, 'uids': list(config.wxpusher_uids),
          'summary': wx_summary, 'contentType': 3, 'content': message}, 'code', 1000),
        ('Bark', bool(bark_endpoint and bark_key), bark_endpoint or '', bark_payload, 'code', 200)]
    results = {}
    for name, enabled, url, payload, key, success in channels:
        LOG.info('%s：%s', name, '已配置' if enabled else '未配置，跳过')
        if enabled and not dry_run:
            try:
                response = post(url, payload)
                results[name] = check_response(name, response, key, success)
                if results[name]:
                    LOG.info('%s 推送接口已受理', name)
            except Exception as exc:
                LOG.warning('%s 推送失败：%s', name, type(exc).__name__)
                results[name] = False
    if dry_run:
        print(f'干跑推送·企业微信（{len(message.encode("utf-8"))} UTF-8 字节）\n{message}')
        print(f'\n干跑推送·Bark（{len(bark_body.encode("utf-8"))} UTF-8 字节）\n{bark_title}\n{bark_body}')
    return results
