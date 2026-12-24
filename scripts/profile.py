"""Render Lyu's profile cards. Run from any directory with Python 3.9+."""

import itertools
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER = 'nagi-hikaru'
NAME = 'lyu'

# These profile fields stay fixed when GitHub Actions refreshes the statistics.
ABOUT = [
    ('School', 'HIT Shenzhen'),
    ('Location', 'Shenzhen, China'),
    ('Focus', 'AI, Backend, CLI tools'),
    ('Languages', 'Go, Python, Java, C'),
    ('Stack', 'Gin, GORM, FastAPI, Eino'),
]

PROJECTS = [
    ('gofuck', 'Shell command correction'),
    ('todo-api', 'Task management API'),
]

CONTACT = [
    ('Blog', 'nagi-hikaru.github.io'),
    ('Email', '420919898@qq.com'),
]

# Colors: background, section heading, key, value, divider, wing highlights, wing shadows
THEMES = {
    "dark": ('#151922', '#fff1f7', '#efbc87', '#cde2f4', '#485364', '#ffe5ef', '#e67baf'),
    "light": ('#f6f8fa', '#25212f', '#894416', '#183f61', '#aab4c1', '#b82865', '#70265a'),
}


def api(path):
    """Fetch JSON and fail on persistent errors so the previous cards stay intact."""
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'lyu-profile'}
    if os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('GH_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GH_TOKEN']

    req = urllib.request.Request('https://api.github.com/' + path, headers=headers)

    # A 202 means GitHub is still computing statistics. Retry with backoff.
    for delay in (2, 4, 8, 16, 0):
        try:
            with urllib.request.urlopen(req, timeout=55) as response:
                if response.status == 204:
                    return []
                if response.status != 202:
                    return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code not in (500, 502, 503, 504) or not delay:
                raise
        except (urllib.error.URLError, TimeoutError):
            if not delay:
                raise

        time.sleep(delay)

    raise RuntimeError('Statistics still being generated. Keeping previous cards.')


def pages(path, search=False):
    """Yield GitHub API results from a path that already contains a query string."""
    for page in itertools.count(1):
        response = api(f'{path}&per_page=100&page={page}')

        # GitHub Search exposes at most 1,000 matches. Reject partial totals.
        if search and (response['incomplete_results'] or response['total_count'] > 1000):
            raise RuntimeError('Incomplete pull request search. Keeping previous cards.')

        rows = response['items'] if search else response
        if not isinstance(rows, list):
            raise ValueError('Invalid GitHub API response')

        yield from rows
        if len(rows) < 100 or (search and page * 100 >= response['total_count']):
            return


def line_totals(repo, commits, uid, use_summary):
    """Return lines added and deleted by this author, excluding merge diffs."""
    # Merges count toward Commits, but their diffs can repeat changes from the parents.
    direct = [c for c in commits if len(c['parents']) < 2]
    if not direct:
        return 0, 0

    # Use the weekly summary only if its commit count matches the non-merge commits.
    if use_summary and len(direct) > 4:
        try:
            authors = api(f'repos/{repo}/stats/contributors')
        except urllib.error.HTTPError as exc:
            if exc.code != 422:
                raise
            authors = []

        for author in authors:
            if (author.get('author') or {}).get('id') == uid and author['total'] == len(direct):
                sums = tuple(sum(w[k] for w in author['weeks']) for k in ('a', 'd'))
                if sum(sums):
                    return sums

    # Use individual diffs for small sets, overlapping histories or missing aggregates.
    added = deleted = 0
    for c in direct:
        diff = api(f"repos/{repo}/commits/{c['sha']}")['stats']
        added += diff['additions']
        deleted += diff['deletions']

    return added, deleted


def collect():
    """Count owned public repos and stars, plus contributions across upstream projects."""
    user = api(f'users/{USER}')
    owned = {
        r['full_name'].lower(): r
        for r in pages(f'users/{USER}/repos?type=owner')
        if not r['private'] and r['owner']['id'] == user['id']
    }
    if not owned or len(owned) != user['public_repos']:
        raise RuntimeError('Incomplete list of public repositories.')

    # Include upstream projects that accepted this user's public pull requests.
    query = f'is:pr is:merged is:public author:{USER} -user:{USER}'
    pulls = pages('search/issues?q=' + urllib.parse.quote_plus(query), search=True)
    upstream = {p['repository_url'].split('/repos/')[1].lower() for p in pulls}
    repos = sorted(owned.keys() | upstream)

    seen = set()
    added = deleted = contributed = 0

    for repo in repos:
        if repo in owned and not owned[repo]['size'] and not owned[repo].get('pushed_at'):
            continue

        try:
            history = list(pages(f'repos/{repo}/commits?author={USER}'))
        except urllib.error.HTTPError as exc:
            if exc.code == 409 and repo in owned and owned[repo]['size'] == 0:
                continue
            raise

        history = [c for c in history if (c.get('author') or {}).get('id') == user['id']]
        if not history:
            continue

        # Count each repository, but count a shared commit only once across forks.
        contributed += 1
        unique = {c['sha']: c for c in history if c['sha'] not in seen}
        seen.update(unique)

        # If a fork shared any commits, fetch diffs only for the remaining ones.
        a, d = line_totals(repo, unique.values(), user['id'], len(unique) == len(history))
        added += a
        deleted += d

    return dict(
        repos=len(owned),
        contributed=contributed,
        commits=len(seen),
        stars=sum(r['stargazers_count'] for r in owned.values()),
        followers=user['followers'],
        additions=added,
        deletions=deleted,
    )


def card(stats, theme, compact=False):
    """Build one SVG from the statistics shared by all four profile variants."""
    count, stars = stats['repos'], stats['stars']
    added, deleted = stats['additions'], stats['deletions']
    bg, title, key, value, rule, rose, mauve = THEMES[theme]

    # Each project or contact adds a 26 px row. Compact cards omit the butterfly.
    contact_y = 267 + 26 * len(PROJECTS)
    stats_y = contact_y + 47 + 26 * len(CONTACT)
    width, height = (600 if compact else 1000), stats_y + 110
    left, right = width - 570, width - 32

    svg = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">'
        ),
        f'<title id="title">Lyu @{USER}</title>',
        (
            f'<desc id="desc">HIT Shenzhen. {count} public repositories, {stars} stars. '
            f'{stats["commits"]} commits, {stats["contributed"]} repositories contributed to, '
            f'{stats["followers"]} followers. {added} lines added, {deleted} deleted.</desc>'
        ),
        '<defs>',
        '<linearGradient id="wings" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="58" y2="467">',
        f'<stop stop-color="{rose}"/><stop offset=".46" stop-color="{mauve}"/>',
        f'<stop offset=".78" stop-color="{rose}"/><stop offset="1" stop-color="{mauve}"/>',
        '</linearGradient></defs>',
        f'<rect width="100%" height="100%" rx="12" fill="{bg}"/>',
        (
            """<g font-family="'SFMono-Regular',Menlo,Consolas,"""
            """'Liberation Mono','DejaVu Sans Mono',monospace" font-size="18">"""
        ),
    ]
    add = svg.append

    if not compact:
        art = (ROOT / 'scripts/butterfly.txt').read_text(encoding='utf-8').splitlines()
        add(
            '<g fill="url(#wings)" font-size="14" font-weight="bold" xml:space="preserve" '
            'style="white-space:pre;font-variant-ligatures:none">'
        )
        for i, line in enumerate(art):
            # Nonbreaking spaces keep browsers from collapsing the ASCII art.
            line = line.replace(" ", chr(160))
            add(
                f'<text x="10" y="{(height - 424) / 2 + 15 * i:.1f}">'
                f'{escape(line, quote=False)}</text>'
            )
        add('</g>')

    def section(y, name):
        start = left + len(name) * 11.6 + 18
        add(
            f'<text x="{left}" y="{y}" fill="{title}" font-size="19" font-weight="bold">'
            f'{escape(name)}</text>'
        )
        add(f'<path d="M{start:.1f} {y - 6} H{right - 10}" stroke="{rule}" stroke-width="1.3"/>')
        add(f'<circle cx="{right - 2}" cy="{y - 6}" r="2" fill="{mauve}"/>')

    def row(y, label, data, x1=left, x2=right):
        data = str(data)
        a = x1 + (len(label) + 1) * 11 + 10
        b = x2 - len(data) * 11 - 10
        if a < b:
            add(
                f'<path d="M{a} {y - 3} H{b}" fill="none" stroke="{rule}" '
                'stroke-dasharray="0.1 8" stroke-width="2" stroke-linecap="round"/>'
            )
        add(f'<text x="{x1}" y="{y}" fill="{key}">{escape(label)}:</text>')
        add(f'<text x="{x2}" y="{y}" fill="{value}" text-anchor="end">{escape(data)}</text>')

    section(43, NAME + '@' + USER)
    for i, (label, data) in enumerate(ABOUT):
        row(72 + 26 * i, label, data)

    section(220, 'Projects')
    for i, pair in enumerate(PROJECTS):
        row(249 + 26 * i, *pair)

    section(contact_y, 'Contact')
    for i, pair in enumerate(CONTACT):
        row(contact_y + 29 + 26 * i, *pair)

    section(stats_y, 'GitHub Stats')
    green, red = ('#7bdc99', '#ff928c') if theme == 'dark' else ('#116d35', '#b62932')
    split = left + 317

    def metric(y, x, label, end, parts):
        content = ''.join(f'<tspan fill="{color}">{escape(text)}</tspan>' for text, color in parts)

        # Estimate monospace text width so large totals fit without crossing the divider.
        chars = len(label) + 2 + sum(len(text) for text, _ in parts)
        size = min(18, (end - x) / (chars * 0.615))
        a = x + (len(label) + 1) * size * 0.61 + 9
        b = end - (chars - len(label) - 2) * size * 0.61 - 9
        if a < b:
            add(
                f'<path d="M{a:.1f} {y - 3} H{b:.1f}" stroke="{rule}" '
                'stroke-dasharray="0.1 8" stroke-width="2" stroke-linecap="round"/>'
            )
        add(
            f'<g font-size="{size:.2f}"><text x="{x}" y="{y}" fill="{key}">{label}:</text>'
            f'<text x="{end}" y="{y}" text-anchor="end" xml:space="preserve">{content}</text></g>'
        )

    first, second, third = stats_y + 29, stats_y + 55, stats_y + 81
    for y in (first, second):
        add(f'<path d="M{split} {y - 14} v17" stroke="{value}" stroke-width="1.35"/>')

    metric(
        first,
        left,
        'Repos',
        split - 13,
        [(f"{count:,} (", value), ('Contributed:', key), (f" {stats['contributed']:,})", value)],
    )
    metric(first, split + 13, 'Stars', right, [(f'{stars:,}', value)])

    metric(second, left, 'Commits', split - 13, [(f"{stats['commits']:,}", value)])
    metric(second, split + 13, 'Followers', right, [(f"{stats['followers']:,}", value)])

    metric(
        third,
        left,
        'Lines of Code on GitHub',
        right,
        [
            (f'{added - deleted:,} (', value),
            (f'{added:,}++', green),
            (', ', value),
            (f'{deleted:,}--', red),
            (')', value),
        ],
    )

    add('</g></svg>')
    return '\n'.join(svg) + '\n'


def render(stats):
    """Write light and dark cards for both desktop and mobile from a single snapshot."""
    print('GitHub Stats', stats)
    target = ROOT / 'assets'
    target.mkdir(exist_ok=True)

    for theme in THEMES:
        for compact in (False, True):
            path = target / (theme + ('-mobile' if compact else '') + '.svg')
            path.write_text(card(stats, theme, compact), encoding='utf-8')


if __name__ == '__main__':
    render(collect())
