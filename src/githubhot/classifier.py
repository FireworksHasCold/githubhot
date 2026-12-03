"""Conservative evidence-based domain labels; no inferred product features."""
import re

RULES = [
    ('AI 应用', r'\b(ai|llm|chatbot|rag|gpt|copilot|agentic|agents?|artificial intelligence|machine learning|diffusion)\b|人工智能|大模型|智能体'),
    ('效率工具', r'\b(productivity|automation|workflow|launcher|note-taking|notetaking|clipboard|assistant|downloader|time.tracking|task.management|cli.tool)\b|效率|自动化|笔记|剪贴板|下载器'),
    ('安全运维', r'\b(security|vulnerability|pentest|monitoring|observability)\b|安全|漏洞|运维'),
    ('数据工程', r'\b(database|etl|analytics|data.pipeline|data.engineering|sql)\b|数据库|数据分析'),
    ('学习资源', r'\b(awesome|tutorial|course|learning.resources|interview|cheatsheet)\b|教程|学习资料'),
    ('前端界面', r'\b(ui|frontend|css|react|vue|design.system)\b|前端|界面'),
    ('基础设施', r'\b(infrastructure|kubernetes|docker|distributed|server|network|runtime)\b|基础设施'),
    ('开发框架', r'\b(framework|sdk|library|compiler)\b|框架|开发库'),
]


def classify(item):
    text = ' '.join([item['full_name'], item.get('description_raw', ''), *item.get('topics', [])]).lower()
    matches = [label for label, pattern in RULES if re.search(pattern, text, re.I)]
    # Resource collections about AI are resources, not runnable AI applications.
    if '学习资源' in matches and re.search(r'\b(awesome|list of|collection of|tutorial|course)\b', text):
        matches = [x for x in matches if x not in ('AI 应用', '效率工具')]
    item.update(categories=(matches or ['开源项目'])[:2], is_ai_app='AI 应用' in matches,
                is_efficiency_tool='效率工具' in matches,
                focus_match=bool(set(matches) & {'AI 应用', '效率工具'}))
    return item


def boards(items, recent_pushed=()):
    ordered = sorted(items, key=lambda p: -p['stars_today'])
    fresh = [p for p in ordered if p['full_name'] not in recent_pushed]
    overall = fresh[:5]
    names = {p['full_name'] for p in overall}
    return overall, [p for p in fresh if p['focus_match'] and p['full_name'] not in names][:5]
