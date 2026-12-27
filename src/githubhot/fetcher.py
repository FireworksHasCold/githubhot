"""Trending HTML parser, README extractor, and rate-limit-aware GitHub API client."""
import base64
import json
import logging
import re
from datetime import date, timedelta
from html import unescape
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)

_SKIP_HEADING_RE = re.compile(
    r'\b(license|contributing|acknowledg|sponsor|star history|table of contents|contents|changelog|citation|'
    r'contributors|community|contact|disclaimer|ethics|legal|warning|safety notice|code of conduct|terms of use)\b|'
    r'目录|许可证|贡献指南|致谢|赞助|更新日志|免责声明|法律声明|道德|使用须知|合规声明',
    re.I,
)
_NOISE_BULLET_RE = re.compile(
    r'^(https?://|npm |pip |brew |curl |git clone|docker |cd |make |cargo |go install|'
    r'see |read |check out |join our|follow us|star this|license|mit license|apache)',
    re.I,
)


def number(value):
    match = re.search(r'[\d,]+', value or '')
    return int(match.group().replace(',', '')) if match else 0


def project(full_name, **values):
    owner, name = full_name.split('/', 1)
    base = dict(
        full_name=full_name,
        owner=owner,
        name=name,
        url='https://github.com/' + full_name,
        description_raw='',
        language='',
        stars_total=0,
        forks=0,
        stars_today=0,
        stars_week=0,
        topics=[],
    )
    base.update(values)
    return base


def _clean_markdown_line(text):
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'<[^>]*>', ' ', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'[*`~_]+', '', text)
    text = re.sub(r'^[\-\*\+•▪◦✅🔥🚀✨⚡📌🎯💡🛠️🔧📦🤖]+\s*', '', text.strip())
    return ' '.join(unescape(text).split()).strip(' -–—|·')


def extract_readme_profile(readme):
    """Extract clean intro paragraphs, feature bullets, and a compact LLM-ready excerpt."""
    if not readme:
        return {'intro': '', 'bullets': [], 'excerpt': ''}
    cleaned = re.sub(r'<!--.*?-->|```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)', '\n', readme, flags=re.S)
    cleaned = re.sub(r'<table.*?</table>', '\n', cleaned, flags=re.S | re.I)
    # Ensure markdown headings are always isolated into their own blocks even without trailing blank lines.
    cleaned = re.sub(r'(?m)^(#{1,6}\s+[^\n]+)$', r'\n\n\1\n\n', cleaned)

    intros = []
    bullets = []
    excerpt_parts = []
    skip_section = False

    for block in re.split(r'\n\s*\n', cleaned):
        raw_lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not raw_lines:
            continue
        first = raw_lines[0]
        if first.startswith('#'):
            heading = _clean_markdown_line(first.lstrip('#'))
            skip_section = bool(_SKIP_HEADING_RE.search(heading))
            if not skip_section and heading and len(excerpt_parts) < 18:
                excerpt_parts.append(f'## {heading}')
            continue
        if skip_section:
            continue

        # Skip Markdown pipe tables and promo/other-projects link bars.
        if any(line.count('|') >= 2 for line in raw_lines):
            continue

        # Collect bullet items inside a list block.
        bullet_lines = [line for line in raw_lines if re.match(r'^(?:[-*+•]|✅|🚀|✨|⚡|🔥|\d+[.)])\s+', line)]
        if bullet_lines and len(bullet_lines) >= len(raw_lines) / 2:
            for line in bullet_lines:
                item_text = _clean_markdown_line(re.sub(r'^\d+[.)]\s+', '', line))
                if len(item_text) < 14 or len(item_text) > 180:
                    continue
                if _NOISE_BULLET_RE.search(item_text):
                    continue
                # Skip TOC-like short navigation links without meaningful detail.
                if item_text.count(' ') <= 1 and not re.search(r'[\u4e00-\u9fff]{6,}', item_text):
                    continue
                if item_text not in bullets and len(bullets) < 4:
                    bullets.append(item_text)
                if len(excerpt_parts) < 18:
                    excerpt_parts.append(f'- {item_text}')
            continue

        # Skip pure badge / HTML / table blocks.
        if first[0] in '|>' and len(raw_lines) == 1:
            candidate = _clean_markdown_line(first.lstrip('> '))
            if len(candidate) >= 24 and not _NOISE_BULLET_RE.search(candidate):
                if len(intros) < 2:
                    intros.append(candidate)
                if len(excerpt_parts) < 18:
                    excerpt_parts.append(candidate)
            continue

        if all(line.startswith(('<a ', '<img ', '[![', '![', '<p align', '</p>', '<div', '</div>', '<h1', '<br')) for line in raw_lines):
            # Extract meaningful text inside centered hero <p><strong>...</strong></p> if present.
            joined_html = ' '.join(raw_lines)
            if '<strong' in joined_html.lower() or '<p' in joined_html.lower():
                hero = _clean_markdown_line(joined_html)
                if len(hero) >= 24 and re.search(r'[.!?。！？]|[\u4e00-\u9fff]{8,}', hero) and not _NOISE_BULLET_RE.search(hero):
                    if len(intros) < 2 and hero not in intros:
                        intros.append(hero)
                    if len(excerpt_parts) < 18:
                        excerpt_parts.append(hero)
            continue

        paragraph = _clean_markdown_line(' '.join(raw_lines))
        if len(paragraph) >= 24 and not _NOISE_BULLET_RE.search(paragraph):
            if re.search(r'[.!?。！？]|[\u4e00-\u9fff]{8,}', paragraph):
                if len(intros) < 2 and paragraph not in intros:
                    intros.append(paragraph)
                if len(excerpt_parts) < 18:
                    excerpt_parts.append(paragraph)

    intro_text = ' '.join(intros)[:520]
    excerpt_text = '\n'.join(excerpt_parts)[:2600]
    return {'intro': intro_text, 'bullets': bullets, 'excerpt': excerpt_text}


def readme_intro(readme):
    """Choose an introductory paragraph, skipping Markdown decoration and setup blocks."""
    return extract_readme_profile(readme)['intro'][:450]


class TrendingParser(HTMLParser):
    def __init__(self, since='daily'):
        super().__init__(convert_charrefs=True)
        self.since = since
        self.items = []
        self.stack = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'article' and 'Box-row' in attrs.get('class', '').split():
            self.current = {'parts': [], 'links': []}
            self.stack = []
        if self.current is None:
            return
        marker = ''
        if tag == 'h2': marker = 'title'
        elif tag == 'p': marker = 'description'
        elif attrs.get('itemprop') == 'programmingLanguage': marker = 'language'
        elif tag == 'a':
            href = attrs.get('href', '')
            marker = 'stars' if href.endswith('/stargazers') else 'forks' if href.endswith('/forks') else ''
            if any(t[1] == 'title' for t in self.stack):
                self.current['links'].append(href)
        if tag not in ('area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'):
            self.stack.append((tag, marker))

    def handle_data(self, data):
        if self.current is not None:
            self.current['parts'].append((' '.join(m for _, m in self.stack if m), data))

    def handle_endtag(self, tag):
        if self.current is None: return
        if tag == 'article':
            self.finish()
            self.current = None
            self.stack = []
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def finish(self):
        def content(marker):
            return ' '.join(t.strip() for m, t in self.current['parts'] if marker in m.split() and t.strip())
        links = [x.strip('/') for x in self.current['links'] if re.fullmatch(r'/[^/\s]+/[^/\s]+/?', x)]
        if not links: return
        all_text = ' '.join(t for _, t in self.current['parts'])
        period_match = re.search(r'([\d,]+)\s+stars?\s+(?:today|this\s+week)', all_text, re.I)
        period_stars = number(period_match.group(1)) if period_match else 0
        item = project(links[0])
        item.update(
            description_raw=content('description'),
            language=content('language'),
            stars_total=number(content('stars')),
            forks=number(content('forks')),
            stars_today=period_stars if self.since == 'daily' else 0,
            stars_week=period_stars if self.since == 'weekly' else 0,
        )
        if not any(p['full_name'] == item['full_name'] for p in self.items):
            self.items.append(item)


class Fetcher:
    def __init__(self, config):
        self.config = config
        self.api_limited = False

    def request(self, url, api=False):
        headers = {'User-Agent': 'GitHubHotDaily/2.0', 'Accept': 'application/vnd.github+json' if api else 'text/html'}
        if api and self.config.github_token:
            headers['Authorization'] = 'Bearer ' + self.config.github_token
        try:
            with urlopen(Request(url, headers=headers), timeout=12) as response:
                raw = response.read().decode('utf-8')
            return json.loads(raw) if api else raw
        except HTTPError as exc:
            if api and exc.code in (403, 429):
                self.api_limited = True
            raise

    def search(self, focus=False, days=14):
        if self.api_limited:
            return []
        since = (date.today() - timedelta(days=days)).isoformat()
        query = f'created:>{since} stars:>20 archived:false'
        if focus:
            query = f'ai OR llm OR agent OR productivity OR automation OR cli OR workflow {query}'
        try:
            data = self.request(
                'https://api.github.com/search/repositories?' + urlencode(
                    {'q': query, 'sort': 'stars', 'order': 'desc', 'per_page': 30}
                ),
                True,
            )
            items = []
            for repo in data.get('items', []):
                item = project(repo['full_name'])
                item.update(
                    description_raw=repo.get('description') or '',
                    language=repo.get('language') or '',
                    stars_total=repo.get('stargazers_count', 0),
                    forks=repo.get('forks_count', 0),
                    topics=repo.get('topics') or [],
                    source='github_search_fallback',
                )
                items.append(item)
            return items
        except Exception as exc:
            LOG.warning('GitHub Search 补充失败：%s', type(exc).__name__)
            return []

    def fetch(self, since='daily'):
        sort_key = 'stars_week' if since == 'weekly' else 'stars_today'
        source_name = 'github_trending_weekly' if since == 'weekly' else 'github_trending'
        try:
            parser = TrendingParser(since=since)
            parser.feed(self.request(f'https://github.com/trending?since={since}'))
            if parser.items:
                return sorted(parser.items, key=lambda p: -p[sort_key]), source_name
        except Exception as exc:
            LOG.warning('Trending (%s) 抓取失败，切换 Search：%s', since, type(exc).__name__)
        items = self.search()
        if not items:
            raise RuntimeError('Trending 与 GitHub Search 均未取得项目，请稍后重试')
        return items, 'github_search_fallback'

    def enrich(self, items):
        for item in items:
            if self.api_limited:
                break
            try:
                repo = self.request('https://api.github.com/repos/' + item['full_name'], True)
                item.update(
                    topics=repo.get('topics') or item.get('topics') or [],
                    stars_total=repo.get('stargazers_count', item['stars_total']),
                    forks=repo.get('forks_count', item['forks']),
                    description_raw=repo.get('description') or item['description_raw'],
                )
                if self.config.llm_api_key and not self.api_limited:
                    item['_readme'] = self.readme(item)
            except Exception as exc:
                LOG.warning('元信息补全降级 %s：%s', item['full_name'], type(exc).__name__)

    def readme(self, item, max_chars=14000):
        result = self.request('https://api.github.com/repos/' + item['full_name'] + '/readme', True)
        return base64.b64decode(result.get('content', '')).decode('utf-8', errors='replace')[:max_chars]

    def enrich_readme_details(self, items):
        """Fetch README excerpts and feature bullets for selected items to enrich summaries."""
        for item in items:
            if self.api_limited:
                break
            try:
                raw_readme = item.get('_readme')
                if raw_readme is None:
                    raw_readme = self.readme(item)
                    item['_readme'] = raw_readme
                profile = extract_readme_profile(raw_readme or '')
                item['_readme_intro'] = profile['intro']
                item['_readme_bullets'] = profile['bullets']
                item['_readme_excerpt'] = profile['excerpt']
                if not item.get('description_raw', '').strip() and profile['intro']:
                    item['description_raw'] = profile['intro']
            except Exception as exc:
                LOG.warning('README 深度提取降级 %s：%s', item['full_name'], type(exc).__name__)

    def fill_missing_descriptions(self, items):
        """Backward-compatible helper for filling missing repository descriptions from README."""
        for item in items:
            if item.get('description_raw', '').strip():
                continue
            try:
                readme = item.get('_readme')
                if readme is None and not self.api_limited:
                    readme = self.readme(item)
                    item['_readme'] = readme
                profile = extract_readme_profile(readme or '')
                item['_readme_intro'] = profile['intro']
                item['_readme_bullets'] = profile['bullets']
                item['_readme_excerpt'] = profile['excerpt']
                item['description_raw'] = profile['intro'][:450]
            except Exception as exc:
                LOG.warning('README 简介提取失败 %s：%s', item['full_name'], type(exc).__name__)
