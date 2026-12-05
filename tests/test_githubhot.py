import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from githubhot.config import Config
from githubhot.fetcher import Fetcher, TrendingParser, project, number
from githubhot.classifier import classify, boards
from githubhot.summarizer import summarize, translate, make_tagline
from githubhot.notifier import notify, build_message, parse_bark, build_bark_body
from githubhot.storage import save, now, load_recent_history, write_json
from githubhot.main import main

HTML = '''<article class="Box-row"><h2><a href="/alice/agent">alice / agent</a></h2>
<p>An <strong>AI</strong> assistant</p><span itemprop="programmingLanguage">Python</span>
<a href="/alice/agent/stargazers"><svg></svg>12,345</a><a href="/alice/agent/forks">1,234</a>
<span>2,345 stars today</span></article><article class="Box-row"><h2><a href="/bob/core">core</a></h2></article>'''


def sample(name='alice/agent', stars=12, description='An AI assistant'):
    p = project(name)
    p.update(stars_today=stars, stars_total=1234, forks=34, description_raw=description, language='Python')
    return classify(p)


def daily(day='2026-12-01'):
    item = summarize(sample(), Config(disable_auto_translate=True))
    item['rank'] = 1
    return dict(date=day, generated_at=now().isoformat(), source='github_trending', summary_mode='fallback',
                stats=dict(trending_pool_size=1, overall_count=1, focus_count=1, focus_in_overall=1),
                overall_top5=[item], focus_top5=[item])


class FetcherTests(unittest.TestCase):
    def test_parser_numbers_nested_and_missing(self):
        parser = TrendingParser(); parser.feed(HTML)
        self.assertEqual(len(parser.items), 2)
        p = parser.items[0]
        self.assertEqual((p['full_name'], p['stars_total'], p['forks'], p['stars_today']), ('alice/agent', 12345, 1234, 2345))
        self.assertEqual(p['description_raw'], 'An AI assistant')
        self.assertEqual(parser.items[1]['language'], '')
        self.assertEqual(parser.items[1]['stars_today'], 0)
        self.assertEqual(number(''), 0)

    def test_fetch_sort_and_stable(self):
        f = Fetcher(Config())
        with patch.object(f, 'request', return_value=HTML):
            pool, source = f.fetch()
        self.assertEqual(source, 'github_trending')
        self.assertEqual(pool[0]['stars_today'], 2345)

    def test_fetch_empty_and_exception_fallback(self):
        for html in ('<html></html>', None):
            f = Fetcher(Config())
            with patch.object(f, 'request', return_value=html, side_effect=OSError() if html is None else None), patch.object(f, 'search', return_value=[sample()]):
                self.assertEqual(f.fetch()[1], 'github_search_fallback')

    def test_all_sources_fail(self):
        f = Fetcher(Config())
        with patch.object(f, 'request', side_effect=OSError()), patch.object(f, 'search', return_value=[]):
            with self.assertRaises(RuntimeError): f.fetch()

    def test_search_mapping_and_unknown_today(self):
        f = Fetcher(Config())
        with patch.object(f, 'request', return_value={'items': [{'full_name': 'a/b', 'stargazers_count': 99, 'description': None}]}) as req:
            p = f.search(focus=True)[0]
        self.assertNotIn('(topic:', req.call_args.args[0])
        self.assertEqual((p['stars_today'], p['stars_total'], p['source']), (0, 99, 'github_search_fallback'))
        with patch.object(f, 'request', side_effect=OSError()): self.assertEqual(f.search(), [])

    def test_rate_limit_stops_metadata(self):
        for code in (403, 429):
            f = Fetcher(Config())
            with patch('githubhot.fetcher.urlopen', side_effect=HTTPError('https://api.github.com', code, 'limited', {}, None)) as call:
                f.enrich([sample(), sample('b/c')])
            self.assertEqual(call.call_count, 1)
            self.assertTrue(f.api_limited)
            self.assertEqual(f.search(), [])

    def test_metadata_and_readme(self):
        f = Fetcher(Config(llm_api_key='test'))
        p = sample()
        with patch.object(f, 'request', side_effect=[{'topics': ['rag'], 'stargazers_count': 77, 'forks_count': 2, 'description': 'Updated'}, {'content': 'aGVsbG8='}]):
            f.enrich([p])
        self.assertEqual(p['_readme'], 'hello')
        self.assertEqual(p['stars_total'], 77)

    def test_missing_description_uses_readme_intro(self):
        f = Fetcher(Config())
        missing = sample(description='')
        existing = sample('b/project', description='Keep the repository description.')
        intro = 'An **AI assistant** that searches documents and prepares a report.'
        readme = f'# Project\n\n[![build](badge.svg)](https://example.com)\n\n```sh\nrun setup\n```\n\n{intro}'
        with patch.object(f, 'readme', return_value=readme) as fetch:
            f.fill_missing_descriptions([missing, existing])
        fetch.assert_called_once_with(missing)
        self.assertEqual(missing['description_raw'], intro.replace('**', ''))
        self.assertEqual(existing['description_raw'], 'Keep the repository description.')


class ClassifierTests(unittest.TestCase):
    def test_focus_and_resource_exclusion(self):
        self.assertTrue(sample()['is_ai_app'])
        self.assertTrue(sample(description='clipboard productivity workflow')['is_efficiency_tool'])
        resource = sample('a/awesome-ai', description='A collection of AI tools')
        self.assertFalse(resource['focus_match'])
        self.assertIn('学习资源', resource['categories'])

    def test_domains_and_maximum(self):
        for description, category in [('security vulnerability', '安全运维'), ('database ETL', '数据工程'), ('React UI', '前端界面'), ('docker infrastructure', '基础设施'), ('SDK framework', '开发框架'), ('nothing specified', '开源项目')]:
            p = sample('a/b', description=description)
            self.assertIn(category, p['categories'])
            self.assertLessEqual(len(p['categories']), 2)

    def test_boards_objective_stable(self):
        pool = [sample('a/core', 20, 'runtime'), sample('a/ai', 10), sample('a/tool', 10, 'productivity')]
        overall, focus = boards(pool)
        self.assertEqual([p['full_name'] for p in overall], ['a/core', 'a/ai', 'a/tool'])
        self.assertEqual(focus, [])


class SummaryTests(unittest.TestCase):
    def test_offline_fallback(self):
        with patch('githubhot.summarizer.translate') as call:
            p = summarize(sample(), Config(disable_auto_translate=True))
        call.assert_not_called()
        self.assertEqual(p['summary_mode'], 'fallback')
        self.assertIn('An AI assistant', p['zh_summary'])
        self.assertEqual(p['zh_tagline'], 'An AI assistant')
        self.assertEqual(len(p['highlights']), 2)

    def test_translation_and_chinese(self):
        with patch('githubhot.summarizer.translate', return_value='一个人工智能助手'):
            self.assertEqual(summarize(sample(), Config())['summary_mode'], 'auto_zh')
        with patch('githubhot.summarizer.translate') as call:
            self.assertEqual(summarize(sample(description='自动化工具'), Config())['summary_mode'], 'auto_zh')
        call.assert_not_called()

    def test_translation_fallback_and_exceptions(self):
        with patch('githubhot.summarizer.request_json', side_effect=[OSError(), {'responseStatus': 200, 'responseData': {'translatedText': '中文翻译'}}]):
            self.assertEqual(translate('test'), '中文翻译')
        with patch('githubhot.summarizer.request_json', side_effect=OSError()):
            self.assertIsNone(translate('test'))
            self.assertEqual(summarize(sample(), Config())['summary_mode'], 'fallback')

    def test_translation_keeps_project_names(self):
        item = sample('cursor/plugins', description='Cursor plugin specification and official plugins')
        with patch('githubhot.summarizer.request_json', side_effect=[
            [[['光标官方插件']]],
            {'responseStatus': 200, 'responseData': {'translatedText': 'ZXQNAME0QXZ 的插件规范和官方插件'}},
        ]) as call:
            self.assertEqual(summarize(item, Config())['zh_tagline'], 'Cursor 的插件规范和官方插件')
        self.assertIn('ZXQNAME0QXZ', call.call_args_list[0].args[0])

    def test_llm_and_invalid_json(self):
        result = dict(zh_tagline='中文定位', zh_summary='这是一个人工智能开源项目，面向关注开源生态与技术选型的开发者，具体能力以项目说明和实际运行结果为准。当前可以结合项目简介及真实热度信息进一步了解。', highlights=['真实简介', '开源项目'], suitable_for='开发者')
        with patch('githubhot.summarizer.request_json', return_value={'choices': [{'message': {'content': json.dumps(result)}}]}) as call:
            self.assertEqual(summarize(sample(), Config(llm_api_key='test'))['summary_mode'], 'llm')
        self.assertGreaterEqual(call.call_args.kwargs.get('timeout', 0), 30)
        for response in ({}, {'choices': [{'message': {'content': 'not json'}}]}):
            with patch('githubhot.summarizer.request_json', return_value=response):
                self.assertEqual(summarize(sample(), Config(llm_api_key='test', disable_auto_translate=True))['summary_mode'], 'fallback')

    def test_make_tagline_prefers_first_clause(self):
        text = '用于漏洞挖掘和外部红队工作的 Claude Code 技能包——85 项技能、16 个斜杠命令'
        self.assertEqual(make_tagline(text, 35), '用于漏洞挖掘和外部红队工作的 Claude Code 技能包')


class NotifyTests(unittest.TestCase):
    def test_repeating_messages_and_legacy(self):
        data = daily()
        self.assertIn('全站热度 Top 5', build_message(data))
        self.assertNotIn('仍在霸榜', build_bark_body(data))
        data['stats'].update(cooldown_days=7, filtered_recent_count=5)
        data['repeating_hot'] = [dict(full_name=f'a/hot{i}', streak_days=3, stars_today=1593)
                                 for i in range(5)]
        message = build_message(data)
        body = build_bark_body(data)
        self.assertIn('今日新面孔 Top 5（近 7 天不重复）', message)
        self.assertIn('hot0（连霸第3天 +1,593）', message)
        self.assertIn('hot2', message)
        self.assertNotIn('hot3', message)
        self.assertIn('hot1(第3天)', body)
        self.assertNotIn('hot2', body)
        for text, maximum in ((message, 4000), (body, 1500)):
            self.assertIn('等5个', text)
            self.assertLessEqual(len(text.encode('utf-8')), maximum)
        self.assertNotRegex(body, r'[\[\]*`#]')
        for item in data['overall_top5']:
            item.update(full_name='测' * 5000, zh_tagline='试' * 5000, url='https://example.com/' + 'a' * 5000)
        self.assertLessEqual(len(build_message(data).encode('utf-8')), 4000)
        self.assertLessEqual(len(build_bark_body(data).encode('utf-8')), 1500)

    def test_size_and_only_overall(self):
        data = daily()
        data['overall_top5'] *= 5
        data['focus_top5'] = [sample('secret/focus')]
        message = build_message(data, 'https://example.com/')
        self.assertLessEqual(len(message.encode('utf-8')), 4000)
        self.assertIn('· AI 应用', message)
        self.assertIn('https://example.com/', message)
        self.assertNotIn('secret/focus', message)

    def test_legacy_fallback_keeps_source_text_and_labels_cumulative_stars(self):
        data = daily()
        data['overall_top5'] = [
            dict(data['overall_top5'][0], zh_tagline='一个值得关注的开源项目',
                 description_raw='Search documents and prepare a report.', source='github_search_fallback'),
            dict(data['overall_top5'][0], zh_tagline='一个值得关注的开源项目', description_raw=''),
        ]
        for render in build_message, build_bark_body:
            text = render(data)
            self.assertIn('Search documents and prepare a report.', text)
            self.assertIn('仓库暂无项目简介', text)
            self.assertIn('累计 1,234 ★', text)
            self.assertNotIn('值得关注', text)
            self.assertIn('\n\n2. ', text)

    def test_channel_isolation(self):
        config = Config(wecom_webhook_url='https://example.com', wxpusher_app_token='test', wxpusher_uids=('uid',))
        with patch('githubhot.notifier.post', side_effect=[OSError(), {'code': 1000}]) as call:
            results = notify(daily(), config)
        self.assertEqual(results, {'企业微信': False, 'WxPusher': True})
        self.assertEqual(call.call_args_list[1].args[1]['contentType'], 3)
        self.assertIn('2026-12-01', call.call_args_list[1].args[1]['summary'])
        with patch('githubhot.notifier.post', return_value={'errcode': 1}):
            self.assertEqual(notify(daily(), Config(wecom_webhook_url='x')), {'企业微信': False})
        with patch('githubhot.notifier.post', return_value={'code': 1000, 'data': [{'code': 1005, 'status': '用户未关注应用'}]}):
            self.assertEqual(notify(daily(), Config(wxpusher_app_token='t', wxpusher_uids=('u',))), {'WxPusher': False})

    def test_dry_run_and_unconfigured(self):
        with patch('githubhot.notifier.post') as post, patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(notify(daily(), Config(), True), {})
            self.assertIn('UTF-8', output.getvalue())
            notify(daily(), Config(wecom_webhook_url='x'), True)
        post.assert_not_called()

    def test_bark_parsing_payload_and_delivery(self):
        self.assertEqual(parse_bark('https://api.day.app/AbCd12345678/这里改成你自己的推送内容'), ('https://api.day.app/push', 'AbCd12345678'))
        self.assertEqual(parse_bark('curl "https://api.day.app/AbCd12345678/Test Title/Body"'), ('https://api.day.app/push', 'AbCd12345678'))
        self.assertEqual(parse_bark('AbCd12345678'), ('https://api.day.app/push', 'AbCd12345678'))
        self.assertEqual(parse_bark('https://bark.example.com:8080/MyKey9999/'), ('https://bark.example.com:8080/push', 'MyKey9999'))
        self.assertEqual(parse_bark('not a url'), (None, None))
        body = build_bark_body(daily())
        self.assertNotIn('**', body)
        self.assertLessEqual(len(body.encode('utf-8')), 1500)
        cfg = Config(site_url='https://example.com/', bark_url='https://api.day.app/AbCd12345678/test')
        with patch('githubhot.notifier.post', return_value={'code': 200}) as call:
            results = notify(daily(), cfg)
        self.assertEqual(results, {'Bark': True})
        self.assertEqual(call.call_args.args[0], 'https://api.day.app/push')
        self.assertEqual(call.call_args.args[1]['device_key'], 'AbCd12345678')
        self.assertEqual(call.call_args.args[1]['url'], 'https://example.com/')


class StorageTests(unittest.TestCase):
    def test_recent_boundaries_streaks_legacy_and_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / 'daily'
            def archive(day, overall=(), focus=(), repeating=()):
                write_json(folder / f'{day}.json', dict(
                    overall_top5=[{'full_name': n} for n in overall],
                    focus_top5=[{'full_name': n} for n in focus],
                    **({'repeating_hot': [{'full_name': n} for n in repeating]} if repeating else {})))
            archive('2026-11-25', ['expired'])
            archive('2026-11-26', ['boundary'])
            archive('2026-11-30', ['a', 'broken-streak'])
            archive('2026-12-01', ['a'], ['focus'])
            archive('2026-12-02', [], ['focus'], ['a'])
            archive('2026-12-03', ['same-day'])
            archive('2026-12-04', ['future'])
            (folder / '2026-11-29.json').write_text('broken', encoding='utf-8')
            with self.assertLogs('githubhot.storage', level='WARNING'):
                recent, streaks = load_recent_history(directory, '2026-12-03')
            self.assertEqual(recent, {'boundary', 'a', 'broken-streak', 'focus'})
            self.assertEqual(streaks, {'a': 3, 'focus': 2})
            self.assertEqual(load_recent_history(directory, '2026-12-03', 0), (set(), {}))
            self.assertEqual(load_recent_history(folder / 'missing', '2026-12-03'), (set(), {}))

    def test_merge_dedupe_and_historical_backfill(self):
        with tempfile.TemporaryDirectory() as directory:
            save(daily(), directory); save(daily('2026-11-30'), directory); save(daily(), directory)
            root = Path(directory)
            index = json.loads((root / 'index.json').read_text(encoding='utf-8'))
            self.assertEqual([r['date'] for r in index['dates']], ['2026-12-01', '2026-11-30'])
            self.assertEqual(json.loads((root / 'latest.json').read_text(encoding='utf-8'))['date'], '2026-12-01')
            self.assertTrue((root / 'daily/2026-11-30.json').exists())
            self.assertEqual(index['dates'][0]['focus_in_overall'], 1)
        self.assertEqual(now().utcoffset().total_seconds(), 28800)

    def test_invalid_index_not_silently_destroyed(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'index.json').write_text('broken', encoding='utf-8')
            with self.assertRaises(json.JSONDecodeError): save(daily(), directory)


class MainTests(unittest.TestCase):
    def test_offline_search_fallback_and_enriched_focus_demotion(self):
        with tempfile.TemporaryDirectory() as directory, patch('githubhot.main.Fetcher') as factory, patch('githubhot.main.Config.from_env', return_value=Config()):
            write_json(Path(directory) / 'daily/2026-12-02.json',
                       dict(overall_top5=[{'full_name': 'a/hot'}], focus_top5=[]))
            f = factory.return_value
            f.fetch.return_value = ([sample('a/hot', 100), sample('a/new', 50)], 'github_trending')
            f.search.return_value = []
            args = ['--date', '2026-12-03', '--no-translate', '--no-push', '--output-dir', directory]
            self.assertEqual(main(args), 0)
            result = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
            self.assertEqual([p['full_name'] for p in result['overall_top5']], ['a/new', 'a/hot'])
            self.assertEqual(result['focus_top5'], [])
            # With enough candidates, demoting a focus item never promotes an overall item into focus.
            f.fetch.return_value = ([sample(f'a/new{i}', 100-i) for i in range(6)], 'github_trending')
            f.enrich.side_effect = lambda items: items[-1].update(description_raw='runtime', topics=[])
            self.assertEqual(main(args), 0)
            result = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
            self.assertEqual(len(result['overall_top5']), 5)
            self.assertEqual(result['focus_top5'], [])

    def test_token_enriches_pool_before_classification(self):
        with tempfile.TemporaryDirectory() as directory, patch('githubhot.main.Fetcher') as factory, patch('githubhot.main.Config.from_env', return_value=Config(github_token='offline-test')):
            f = factory.return_value
            f.fetch.return_value = ([sample(f'a/item{i}', 100-i, 'runtime') for i in range(6)], 'github_trending')
            f.enrich.side_effect = lambda items: items[-1].update(description_raw='AI assistant')
            self.assertEqual(main(['--no-translate', '--no-push', '--output-dir', directory]), 0)
            result = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
            self.assertEqual(result['focus_top5'][0]['full_name'], 'a/item5')
            f.enrich.assert_called_once()
            self.assertEqual(len(f.enrich.call_args.args[0]), 6)

    def test_cooldown_pipeline_search_and_disjoint_boards(self):
        with tempfile.TemporaryDirectory() as directory, patch('githubhot.main.Fetcher') as factory, patch('githubhot.main.Config.from_env', return_value=Config()):
            for day in ('2026-12-01', '2026-12-02'):
                write_json(Path(directory) / 'daily' / f'{day}.json',
                           dict(overall_top5=[{'full_name': 'a/hot'}], focus_top5=[]))
            f = factory.return_value
            f.fetch.return_value = ([sample('a/hot', 100), sample('a/new', 90)], 'github_trending')
            # Duplicates, cooled projects and non-focus matches must all be excluded.
            f.search.side_effect = lambda focus: ([sample('a/hot'), sample('a/new')] +
                [sample(f'a/fresh{i}', 0) for i in range(9)] + [sample('a/plain', 0, 'runtime')])
            self.assertEqual(main(['--date', '2026-12-03', '--no-translate', '--no-push', '--output-dir', directory]), 0)
            data = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
            overall = {p['full_name'] for p in data['overall_top5']}
            focus = {p['full_name'] for p in data['focus_top5']}
            self.assertEqual((len(overall), len(focus)), (5, 5))
            self.assertFalse(overall & focus)
            self.assertNotIn('a/hot', overall | focus)
            self.assertEqual(data['repeating_hot'][0]['streak_days'], 3)
            self.assertEqual(data['stats']['filtered_recent_count'], 1)
            self.assertEqual(data['stats']['repeating_hot_count'], 1)
            self.assertEqual(data['stats']['cooldown_days'], 7)
            self.assertEqual([c.kwargs for c in f.search.call_args_list], [{'focus': False}, {'focus': True}])
            self.assertEqual(len(f.enrich.call_args.args[0]), 10)

    def test_cooldown_config_and_cli_validation(self):
        for value, expected in (('', 7), ('bad', 7), ('-1', 7), ('0', 0), ('3', 3)):
            with patch.dict('os.environ', {'COOLDOWN_DAYS': value}):
                self.assertEqual(Config.from_env().cooldown_days, expected)
        with self.assertRaises(SystemExit), patch('sys.stderr', new_callable=io.StringIO):
            main(['--cooldown-days', '-1'])
        with tempfile.TemporaryDirectory() as directory, patch('githubhot.main.Fetcher') as factory:
            f = factory.return_value
            f.fetch.return_value = ([sample()], 'github_trending')
            f.search.return_value = []
            self.assertEqual(main(['--cooldown-days', '0', '--no-push', '--no-translate', '--output-dir', directory]), 0)
            self.assertEqual(json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))['stats']['cooldown_days'], 0)

    def test_metadata_reclassifies_focus_by_heat(self):
        with tempfile.TemporaryDirectory() as directory, patch('githubhot.main.Fetcher') as factory:
            f = factory.return_value
            pool = [sample('a/unknown', 99, 'a project')] + [sample(f'a/ai{i}', 20-i) for i in range(5)]
            f.fetch.return_value = (pool, 'github_trending')
            def enrich(items):
                items[0]['description_raw'] = 'productivity downloader'
            f.enrich.side_effect = enrich
            self.assertEqual(main(['--no-translate', '--no-push', '--output-dir', directory]), 0)
            data = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
            self.assertFalse({p['full_name'] for p in data['overall_top5']} &
                             {p['full_name'] for p in data['focus_top5']})
            self.assertEqual(data['stats']['focus_in_overall'], 5)

    def test_pipeline_and_strict_push(self):
        with tempfile.TemporaryDirectory() as directory, patch('githubhot.main.Fetcher') as factory, patch('githubhot.main.notify', return_value={'企业微信': False}):
            f = factory.return_value
            f.fetch.return_value = ([sample()], 'github_trending'); f.search.return_value = []
            args = ['--no-translate', '--date', '2026-12-01', '--output-dir', directory]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args + ['--strict-push']), 2)
            self.assertEqual(main(args + ['--no-push']), 0)
            data = json.loads((Path(directory) / 'latest.json').read_text(encoding='utf-8'))
            self.assertEqual(data['overall_top5'][0]['rank'], 1)
            self.assertIn('suitable_for', data['overall_top5'][0])
            self.assertEqual(data['focus_top5'], [])

    def test_collection_failure(self):
        with patch('githubhot.main.Fetcher') as factory:
            factory.return_value.fetch.side_effect = RuntimeError('offline')
            self.assertEqual(main(['--no-push']), 1)

    def test_frontend_and_entry_guards(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / 'docs' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('type="module"', html)
        self.assertTrue((root / 'scripts' / 'run_daily.py').exists())


if __name__ == '__main__': unittest.main()
