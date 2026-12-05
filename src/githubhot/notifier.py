"""Isolated, size-bounded Markdown notifications."""
import json
import logging
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .summarizer import make_tagline

LOG = logging.getLogger(__name__)


def safe_text(value, limit=80):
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


def project_intro(item, limit):
    if item.get('summary_mode') == 'fallback':
        text = item.get('description_raw')
    else:
        text = item.get('zh_tagline') or item.get('description_raw')
    return make_tagline(safe_text(text or '仓库暂无项目简介', 450), limit)


def project_heat(item):
    if item.get('source') == 'github_search_fallback':
        return f"累计 {item['stars_total']:,} ★"
    return f"今日 +{item['stars_today']:,} ★"


def build_message(data, site_url=''):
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
    # Defensive UTF-8 cap; normal five-item messages are substantially shorter.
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


def build_bark_body(data):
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
    # Keep well below APNs 4 KB payload limit.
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
    message = build_message(data, config.site_url)
    bark_endpoint, bark_key = parse_bark(config.bark_url)
    bark_payload = {
        'device_key': bark_key or '',
        'title': f"GitHub 每日热榜 · {data['date']}",
        'body': build_bark_body(data),
        'group': 'GitHubHotDaily',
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
          'summary': f"GitHub 每日热榜 Top 5 ({data['date']})", 'contentType': 3, 'content': message}, 'code', 1000),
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
    if dry_run: print(f'干跑推送（{len(message.encode("utf-8"))} UTF-8 字节）\n{message}')
    return results
