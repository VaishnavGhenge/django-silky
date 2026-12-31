"""Sphinx configuration. Build the whole website with `python website/build.py`."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GITHUB = 'https://github.com/VaishnavGhenge/django-silky'

project = 'django-silky'
copyright = '2014, Michael Ford, and the django-silky contributors'
html_title = 'django-silky docs'
html_baseurl = 'https://vaishnavghenge.github.io/django-silky/docs/'

extensions = ['myst_parser', 'sphinx_copybutton']
exclude_patterns = ['_build', 'superpowers']
myst_enable_extensions = ['colon_fence', 'deflist']
myst_heading_anchors = 3
# The migration guide and the changelog are also read on GitHub, where these links work.
suppress_warnings = ['myst.header']

html_theme = 'furo'
html_static_path = ['_static']
templates_path = ['_templates']
html_css_files = ['silky.css']
html_favicon = '../silk/static/silk/favicon-32x32.png'
html_show_sphinx = False
html_copy_source = False
html_theme_options = {
    'source_repository': GITHUB,
    'source_branch': 'main',
    'source_directory': 'docs/',
    'light_css_variables': {
        'color-brand-primary': '#0c4b33',
        'color-brand-content': '#1a7a52',
        'color-brand-visited': '#1a7a52',
        'color-background-secondary': '#f3f6f4',
        'color-background-border': '#d3ded8',
        'color-foreground-primary': '#0f1f18',
        'color-inline-code-background': '#eaf1ed',
    },
    'dark_css_variables': {
        'color-brand-primary': '#5cc99d',
        'color-brand-content': '#5cc99d',
        'color-brand-visited': '#5cc99d',
        'color-background-primary': '#0d1512',
        'color-background-secondary': '#14201b',
        'color-background-border': '#2c3f36',
        'color-foreground-primary': '#e6efea',
        'color-inline-code-background': '#1a2a23',
    },
}

# Pages whose text lives in the root of the repository, where GitHub and PyPI show it.
ROOT_PAGES = {'migrating': 'MIGRATING.md', 'changelog': 'CHANGELOG.md'}


def read_root_page(app, docname, source):
    if docname not in ROOT_PAGES:
        return
    app.env.note_dependency(str(ROOT / ROOT_PAGES[docname]))
    text = (ROOT / ROOT_PAGES[docname]).read_text()
    text = text.replace('](README.md#how-queries-are-stored)', '](storage.md#read-recordings-from-your-own-code)')
    for name in ('README.md', 'LICENSE', 'benchmarks/'):
        text = text.replace(f']({name}', f']({GITHUB}/blob/main/{name}')
    text = text.replace('](MIGRATING.md', '](migrating.md').replace('](CHANGELOG.md', '](changelog.md')
    source[0] += '\n' + text


def setup(app):
    app.connect('source-read', read_root_page)
