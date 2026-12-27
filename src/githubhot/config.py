"""Environment configuration. Secrets are never persisted."""
import os
from dataclasses import dataclass


def _int_env(name, default, minimum=0, maximum=None):
    raw = os.getenv(name, '').strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if value < minimum or (maximum is not None and value > maximum):
        return default
    return value


@dataclass
class Config:
    github_token: str = ''
    site_url: str = ''
    wecom_webhook_url: str = ''
    wxpusher_app_token: str = ''
    wxpusher_uids: tuple = ()
    bark_url: str = ''
    llm_api_base: str = 'https://api.openai.com/v1'
    llm_api_key: str = ''
    llm_model: str = 'gpt-4o-mini'
    github_models_enabled: bool = False
    github_models_base: str = 'https://models.github.ai/inference'
    github_models_model: str = 'openai/gpt-4o-mini'
    disable_auto_translate: bool = False
    cooldown_days: int = 7
    weekly_max_returns: int = 2
    weekly_cooldown_weeks: int = 4

    @classmethod
    def from_env(cls):
        values = {key: os.getenv(key.upper(), '').strip() for key in
                  ('github_token', 'site_url', 'wecom_webhook_url', 'wxpusher_app_token', 'bark_url', 'llm_api_key')}
        values.update(
            wxpusher_uids=tuple(x.strip() for x in os.getenv('WXPUSHER_UIDS', '').split(',') if x.strip()),
            llm_api_base=os.getenv('LLM_API_BASE', '').strip() or cls.llm_api_base,
            llm_model=os.getenv('LLM_MODEL', '').strip() or cls.llm_model,
            github_models_enabled=os.getenv('USE_GITHUB_MODELS', '').strip().lower() in ('1', 'true', 'yes'),
            github_models_base=os.getenv('GITHUB_MODELS_BASE', '').strip() or cls.github_models_base,
            github_models_model=os.getenv('GITHUB_MODELS_MODEL', '').strip() or cls.github_models_model,
            disable_auto_translate=os.getenv('DISABLE_AUTO_TRANSLATE', '').strip().lower() in ('1', 'true'),
            cooldown_days=_int_env('COOLDOWN_DAYS', 7, minimum=0),
            weekly_max_returns=_int_env('WEEKLY_MAX_RETURNS', 2, minimum=0, maximum=3),
            weekly_cooldown_weeks=_int_env('WEEKLY_COOLDOWN_WEEKS', 4, minimum=0, maximum=12),
        )
        return cls(**values)
