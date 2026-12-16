import os
from urllib.parse import urlparse
from openai import OpenAI

HKUST_BASE_URL = 'https://hkust.azure-api.net/hkust-genai/v1'
OPENAI_BASE_URL = 'https://api.openai.com/v1'

PROVIDERS = {
    'HKUST GenAI': {
        'base_url': HKUST_BASE_URL,
        'auth_mode': 'api-key',
        'environment_keys': ('COURSEPILOT_HKUST_API_KEY', 'HKUST_API_KEY'),
        'secret_keys': ('COURSEPILOT_HKUST_API_KEY', 'HKUST_API_KEY'),
    }
}

HKUST_CHAT_MODELS = [
    'gpt-4o-mini', 'gpt-4.1-mini', 'gpt-4o', 'gpt-5-mini', 'gpt-5-nano',
    'gpt-5.6-luna', 'gpt-5.6-sol', 'gpt-5.6-terra'
]
OPENAI_CHAT_MODELS = ['gpt-4o-mini', 'gpt-4.1-mini', 'gpt-4o']
EMBEDDING_MODELS = ['text-embedding-3-small', 'text-embedding-3-large']


def provider_config(provider):
    try:
        return PROVIDERS[provider]
    except KeyError:
        raise ValueError('Choose a supported API provider.') from None


def get_api_key(provider, secrets=None):
    config = provider_config(provider)
    for name in config['environment_keys']:
        value = os.environ.get(name, '').strip()
        if value:
            return value
    if secrets is not None:
        for name in config['secret_keys']:
            try:
                value = str(secrets.get(name, '')).strip()
            except Exception:
                value = ''
            if value:
                return value
    return ''


def make_client(key, base_url, auth_mode='bearer', timeout=35):
    url = (base_url or '').strip().rstrip('/')
    parsed = urlparse(url)
    if not key or not key.strip():
        raise ValueError('The selected API provider has no configured API key.')
    if parsed.scheme != 'https' or not parsed.hostname:
        raise ValueError('The configured API endpoint must use HTTPS.')
    if parsed.hostname not in {'hkust.azure-api.net', 'api.openai.com'}:
        raise ValueError('Only the configured HKUST and OpenAI endpoints are supported.')
    if parsed.username or parsed.password or parsed.port not in (None, 443) or parsed.query or parsed.fragment:
        raise ValueError('The configured API endpoint is invalid.')

    headers = {'api-key': key.strip()} if auth_mode == 'api-key' else None
    return OpenAI(
        api_key=key.strip(),
        base_url=url,
        default_headers=headers,
        timeout=timeout,
        max_retries=0,
    )

def safe_api_error(error, secret=None):
    status = getattr(error, 'status_code', None)
    if status == 400:
        detail = getattr(error, 'message', '')
        if detail:
            detail = str(detail)
            if secret:
                detail = detail.replace(secret, '[redacted]')
            return 'The provider rejected the request: ' + detail[:240]
        return 'The provider rejected the request (HTTP 400).'
    messages = {
        401: 'Authentication failed. Check the API key configured for this provider.',
        403: 'Access denied. Check the provider subscription and model permissions.',
        404: 'The API endpoint or selected model was not found.',
        429: 'The provider rate limit or quota was reached.',
    }
    return messages.get(status, 'API request failed. Check provider settings.')
