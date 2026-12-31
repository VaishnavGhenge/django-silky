"""Builds the website into _site/: the landing page at / and the Sphinx docs at /docs/.

    pip install --group docs
    python website/build.py
    python -m http.server --directory _site
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

from charts import chart

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / '_site'
URL = 'https://vaishnavghenge.github.io/django-silky/'
NOT_PAGES = {'genindex.html', 'search.html'}


def main():
    shutil.rmtree(SITE, ignore_errors=True)
    home = SITE / 'index.html'
    static = ROOT / 'silk' / 'static' / 'silk'
    shutil.copytree(ROOT / 'website', SITE, ignore=shutil.ignore_patterns('*.py', '__pycache__'))
    # <!-- chart: metric | caption --> in the landing page
    home.write_text(re.sub(r'<!-- chart: (\S+) \| (.*?) -->', lambda m: chart(m[1], m[2], skip=['silky-previous']), home.read_text()))
    shutil.copytree(ROOT / 'docs' / 'images', SITE / 'img', dirs_exist_ok=True)
    shutil.copytree(static / 'fonts', SITE / 'fonts')
    shutil.copy(static / 'favicon-32x32.png', SITE / 'img')
    subprocess.run([sys.executable, '-m', 'sphinx', '-W', '--keep-going', '-q', '-b', 'html',
                    '-d', str(ROOT / 'docs' / '_build' / 'doctrees'), str(ROOT / 'docs'), str(SITE / 'docs')], check=True)

    pages = ['', *(f'docs/{p.name}' for p in sorted((SITE / 'docs').glob('*.html')) if p.name not in NOT_PAGES)]
    urls = ''.join(f'<url><loc>{URL}{page}</loc></url>' for page in pages)
    (SITE / 'sitemap.xml').write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
    # Without it GitHub Pages can drop folders that start with an underscore, such as docs/_static.
    (SITE / '.nojekyll').touch()
    print(f'Built {len(pages)} pages in {SITE}')


if __name__ == '__main__':
    main()
