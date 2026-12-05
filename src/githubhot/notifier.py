"""Isolated, size-bounded Markdown notifications."""
import json
import logging
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)


def safe_text(value, limit=80):
    return re.sub(r'[\r\n\[\]<>*`#]', '', str(value))[:limit]


def safe_url(value):
    return value if isinstance(value, str) and re.match(r'^https?://[^\s<>]+$', value) else ''


def build_message(data, site_url=''):
    stats = data.get('stats', {})
    title = (f"今日新面孔 Top 5（近 {stats['cooldown_days']} 天不重复）"
             if stats.get('cooldown_days', 0) > 0 and stats.get('filtered_recent_count', 0) > 0
             else '全站热度 Top 5')
    lines = [f"## GitHub 每日热榜 · {data['date']}", title]
    for i, item in enumerate(data['overall_top5'], 1):
        tags = ''.join('[' + c + ']' for c in ('AI 应用', '效率工具') if c in item['categories'])
        lines.extend([f"{i}. **{safe_text(item['full_name'])}** +{item['stars_today']:,} Star {tags}",
                      safe_text(item['zh_tagline'], 35), safe_url(item['url'])])
    if data.get('repeating_hot'):
        lines.append(repeating_line(data['repeating_hot'], 3))
    if data['source'] == 'github_search_fallback': lines.append('注：本日为近 14 天新建高星仓库兜底榜，今日增星未知，显示为 0。')
    if safe_url(site_url): lines.extend(['查看完整中文速读、AI 与效率精选及历史归档：', safe_url(site_url)[:500]])
    message = '\n'.join(lines)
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
    lines = []
    for i, item in enumerate(data['overall_top5'], 1):
        tags = '、'.join(c for c in ('AI 应用', '效率工具') if c in item['categories'])
        suffix = (' ' + tags) if tags else ''
        lines.append(f"{i}. {safe_text(item['full_name'], 50)} (+{item['stars_today']:,}){suffix}")
        lines.append(f"   {safe_text(item['zh_tagline'], 35)}")
    if data.get('repeating_hot'):
        lines.append(repeating_line(data['repeating_hot'], 2, bark=True))
    if data['source'] == 'github_search_fallback':
        lines.append('注：本日为兜底榜，今日增星未知。')
    lines.append('点击查看完整中文速读与 AI 精选')
    body = '\n'.join(lines)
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
    if safe_url(config.site_url):
        bark_payload['url'] = safe_url(config.site_url)[:500]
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
