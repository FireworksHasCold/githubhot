"""Trending HTML parser and rate-limit-aware GitHub API client."""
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


def number(value):
    match = re.search(r'[\d,]+', value or '')
    return int(match.group().replace(',', '')) if match else 0


def project(full_name, **values):
    owner, name = full_name.split('/', 1)
    return dict(full_name=full_name, owner=owner, name=name,
                url='https://github.com/' + full_name, description_raw='', language='',
                stars_total=0, forks=0, stars_today=0, topics=[], **values)


def readme_intro(readme):
    """Choose an introductory paragraph, skipping Markdown decoration and setup blocks."""
    readme = re.sub(r'<!--.*?-->|```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)', '', readme, flags=re.S)
    for paragraph in re.split(r'\n\s*\n', readme):
        paragraph = paragraph.strip()
        if not paragraph or paragraph[0] in '#!<>|`-+*' or re.match(r'\d+[.)]\s', paragraph):
            continue
        paragraph = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', paragraph)
        paragraph = re.sub(r'https?://\S+|<[^>]*>|[*`]', '', paragraph)
        paragraph = ' '.join(unescape(paragraph).split())
        if len(paragraph) >= 24 and re.search(r'[.!?。！？]', paragraph):
            return paragraph[:450]
    return ''


class TrendingParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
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
        today = re.search(r'([\d,]+)\s+stars?\s+today', all_text, re.I)
        item = project(links[0])
        item.update(description_raw=content('description'), language=content('language'),
                    stars_total=number(content('stars')), forks=number(content('forks')),
                    stars_today=number(today.group(1)) if today else 0)
        if not any(p['full_name'] == item['full_name'] for p in self.items): self.items.append(item)


class Fetcher:
    def __init__(self, config):
        self.config = config
        self.api_limited = False

    def request(self, url, api=False):
        headers = {'User-Agent': 'GitHubHotDaily/1.0', 'Accept': 'application/vnd.github+json' if api else 'text/html'}
        if api and self.config.github_token: headers['Authorization'] = 'Bearer ' + self.config.github_token
        try:
            with urlopen(Request(url, headers=headers), timeout=20) as response:
                raw = response.read().decode('utf-8')
            return json.loads(raw) if api else raw
        except HTTPError as exc:
            if api and exc.code in (403, 429): self.api_limited = True
            raise

    def search(self, focus=False):
        if self.api_limited: return []
        since = (date.today() - timedelta(days=14)).isoformat()
        query = f'created:>{since} stars:>5 archived:false'
        if focus: query = f'ai OR llm OR agent OR productivity OR automation {query}'
        try:
            data = self.request('https://api.github.com/search/repositories?' + urlencode({'q': query, 'sort': 'stars', 'order': 'desc', 'per_page': 30}), True)
            items = []
            for repo in data.get('items', []):
                item = project(repo['full_name'])
                item.update(description_raw=repo.get('description') or '', language=repo.get('language') or '',
                            stars_total=repo.get('stargazers_count', 0), forks=repo.get('forks_count', 0),
                            topics=repo.get('topics') or [], source='github_search_fallback')
                items.append(item)
            return items
        except Exception as exc:
            LOG.warning('GitHub Search 补充失败：%s', type(exc).__name__)
            return []

    def fetch(self):
        try:
            parser = TrendingParser()
            parser.feed(self.request('https://github.com/trending?since=daily'))
            if parser.items:
                return sorted(parser.items, key=lambda p: -p['stars_today']), 'github_trending'
        except Exception as exc:
            LOG.warning('Trending 抓取失败，切换 Search：%s', type(exc).__name__)
        items = self.search()
        if not items: raise RuntimeError('Trending 与 GitHub Search 均未取得项目，请稍后重试')
        return items, 'github_search_fallback'

    def enrich(self, items):
        for item in items:
            if self.api_limited: break
            try:
                repo = self.request('https://api.github.com/repos/' + item['full_name'], True)
                item.update(topics=repo.get('topics') or [], stars_total=repo.get('stargazers_count', item['stars_total']),
                            forks=repo.get('forks_count', item['forks']), description_raw=repo.get('description') or item['description_raw'])
                if self.config.llm_api_key and not self.api_limited:
                    item['_readme'] = self.readme(item)
            except Exception as exc:
                LOG.warning('元信息补全降级 %s：%s', item['full_name'], type(exc).__name__)

    def readme(self, item):
        result = self.request('https://api.github.com/repos/' + item['full_name'] + '/readme', True)
        return base64.b64decode(result.get('content', '')).decode('utf-8', errors='replace')[:1500]

    def fill_missing_descriptions(self, items):
        for item in items:
            if item['description_raw'].strip():
                continue
            try:
                readme = item.get('_readme')
                if readme is None and not self.api_limited:
                    readme = self.readme(item)
                    if self.config.llm_api_key:
                        item['_readme'] = readme
                item['description_raw'] = readme_intro(readme or '')
            except Exception as exc:
                LOG.warning('README 简介提取失败 %s：%s', item['full_name'], type(exc).__name__)
