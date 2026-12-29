import json
import os

SILK = os.environ['BENCH_SILK'] == '1'

SECRET_KEY = 'benchmark'
DEBUG = False
ALLOWED_HOSTS = ['*']
USE_TZ = True
ROOT_URLCONF = 'config.urls'
STATIC_URL = '/static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'django.contrib.sessions',
    *(['silk'] if SILK else []),
    'shop',
]
MIDDLEWARE = [
    *(['silk.middleware.SilkyMiddleware'] if SILK else []),
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
]
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': ['django.template.context_processors.request']},
}]
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': '127.0.0.1',
        'PORT': os.environ['BENCH_PG_PORT'],
        'USER': 'postgres',
        'NAME': os.environ['BENCH_DB'],
        'CONN_MAX_AGE': None,
    },
}

# Keep every recording, so the number of recorded requests can be checked.
SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT = 0

globals().update(json.loads(os.environ.get('BENCH_SETTINGS') or '{}'))
