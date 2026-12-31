"""Bar charts of benchmarks/overhead/results.json, for the landing page and the docs.

Each chart is a table, so it reads without CSS and in a screen reader.
"""
import json
from html import escape
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / 'benchmarks' / 'overhead' / 'results.json'
MORE_IS_BETTER = {'rps'}
PAGES = ['ping', 'orders', 'varied', 'slow', 'body']


def number(value):
    return f'{value:.0f}' if value >= 10 else f'{value:.1f}' if value >= 1 else f'{value:.2f}'


def span(low, high):
    low, high = number(low), number(high)
    return low if low == high else f'{low} to {high}'


def chart(metric, caption, skip=()):
    """An HTML table with one bar per tool, best first. A range is drawn as a solid and a pale part."""
    data = json.loads(SOURCE.read_text())
    rows = [(key, *tool[metric]) for key, tool in data['tools'].items() if metric in tool and key not in skip]
    rows.sort(key=lambda row: row[1] + row[2], reverse=metric in MORE_IS_BETTER)
    top = max(high for _, _, high in rows)
    out = [f'<table class="bars"><caption>{escape(caption)}</caption><colgroup><col><col></colgroup>',
           '<thead class="sr"><tr><th>Tool</th><th>Value</th></tr></thead><tbody>']
    for key, low, high in rows:
        solid, end = max(low, 0) / top * 100, max(high, 0) / top * 100
        pale = f'<i class="more" style="--from:{solid:.1f};--to:{end:.1f}"></i>' if end > solid else ''
        us = ' class="us"' if key == 'silky' else ''
        out.append(f'<tr{us}><th scope="row">{escape(data["names"][key])}</th>'
                   f'<td style="--at:{end:.1f}"><i style="--to:{solid:.1f}"></i>{pale}<span>{span(low, high)}</span></td></tr>')
    return ''.join(out) + '</tbody></table>'


def table(kind):
    """An HTML table with every tool: `load`, or `wait`, `cpu` or `stored` for each page."""
    data = json.loads(SOURCE.read_text())
    if kind == 'load':
        heads = ['Requests per second', 'Slowest to fastest round', 'Median, ms', 'p95, ms']
    else:
        heads = PAGES
    rows = []
    for key, tool in data['tools'].items():
        if kind == 'load':
            cells = [span(*tool['rps']), span(tool['rps_low'][0], tool['rps_high'][1]), span(*tool['median']), span(*tool['p95'])]
        elif f'{kind}.ping' in tool:
            cells = [span(*tool[f'{kind}.{page}']) for page in PAGES]
        else:
            continue
        name = escape(data['names'][key])
        rows.append(f'<tr><th scope="row">{f"<strong>{name}</strong>" if key == "silky" else name}</th>'
                    + ''.join(f'<td>{cell}</td>' for cell in cells) + '</tr>')
    return ('<div class="table-wrapper"><table class="docutils results"><thead><tr><th scope="col">Tool</th>'
            + ''.join(f'<th scope="col">{head}</th>' for head in heads) + f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
