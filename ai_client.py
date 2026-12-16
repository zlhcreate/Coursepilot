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


def available_chat_models(key, base_url, auth_mode='bearer', client=None):
    if not key or not key.strip():
        raise ValueError('No API key is configured for the selected provider.')
    c = client or make_client(key, base_url, auth_mode, timeout=20)
    excluded = ('embedding', 'dall-e', 'image', 'whisper', 'tts', 'moderation', 'audio')
    return sorted({
        model.id.strip()
        for model in c.models.list().data
        if isinstance(getattr(model, 'id', None), str)
        and model.id.strip()
        and not any(word in model.id.lower() for word in excluded)
    })


def safe_api_error(error):
    name = type(error).__name__
    status = getattr(error, 'status_code', None)
    if name == 'AuthenticationError' or status == 401:
        return 'Authentication failed. Check the API key configured for this provider.'
    if name == 'PermissionDeniedError' or status == 403:
        return 'Access denied. Check the provider subscription and model permissions.'
    if name == 'NotFoundError' or status == 404:
        return 'The API endpoint or selected model was not found.'
    if name == 'RateLimitError' or status == 429:
        return 'The provider rate limit or quota was reached.'
    if name in ('APITimeoutError', 'TimeoutError'):
        return 'The provider timed out. Retry the request.'
    if name == 'APIConnectionError':
        return 'Could not connect to the configured API provider.'
    if name == 'BadRequestError' or status == 400:
        return 'The provider rejected the request. Check the selected model and API support.'
    return 'API request failed (' + name + '). Check provider settings; credentials are not shown.'
