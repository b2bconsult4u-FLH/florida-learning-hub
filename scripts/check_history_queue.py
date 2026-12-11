#!/usr/bin/env python3
"""Warn through a GitHub issue when the Today in Florida History queue needs attention.

Reads the queue only; never publishes or edits an entry.
"""
import hashlib
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import publish_today_history as publish

WARN_BELOW_DAYS = 7
OWNER = 'b2bconsult4u-FLH'
BOT = 'github-actions[bot]'
TITLE = 'Today in Florida History: article queue needs attention'
MARKER = '<!-- flh-queue-warning:'
APPROVED = 'Approved for Publication'


def entry_problem(root, item):
    """Return why an approved, unpublished entry would fail to publish, or None."""
    if (root / item['live_file']).exists():
        return None
    staged = root / 'today-history-queue' / item['staged_file']
    if not staged.is_file():
        return 'staged page is missing: ' + item['staged_file']
    article = staged.read_text(encoding='utf-8')
    try:
        publish.validate_editorial(item, article)
        publish.validate_images(item, article)
        publish.validate_page(item, article)
    except (ValueError, KeyError) as exc:
        return str(exc)
    return None


def inspect(data, today, root, threshold=WARN_BELOW_DAYS):
    start = date.fromisoformat(today)
    upcoming = [x for x in data['entries'] if x['publish_date'] >= today]
    by_date = {}
    for item in upcoming:
        if item.get('status') == APPROVED:
            by_date.setdefault(item['publish_date'], []).append(item)
    problems = {}
    for day, items in sorted(by_date.items()):
        if len(items) > 1:
            problems[day] = 'more than one approved entry'
            continue
        try:
            reason = entry_problem(root, items[0])
        except (OSError, KeyError, UnicodeError) as exc:
            reason = f'entry cannot be read: {exc!r}'
        if reason:
            problems[day] = reason

    def ready(day):
        return day.isoformat() in by_date and day.isoformat() not in problems

    covered = 0
    while ready(start + timedelta(days=covered + 1)):
        covered += 1
    return {
        'today': today,
        'today_ready': ready(start),
        'days_covered': covered,
        'first_gap': (start + timedelta(days=covered + 1)).isoformat(),
        'problems': problems,
        'unapproved': sorted(x['publish_date'] for x in upcoming if x.get('status') != APPROVED),
        'threshold': threshold,
    }


def needs_attention(report):
    return (not report['today_ready'] or report['days_covered'] < report['threshold']
            or bool(report['problems']))


def describe(report):
    lines = [f"Checked for **{report['today']}** (Eastern).", '']
    if not report['today_ready']:
        lines.append('- **Today has no publishable approved article.**')
    lines.append(f"- Approved, ready days after today: **{report['days_covered']}** "
                 f"(warning below {report['threshold']})")
    lines.append(f"- First day that is not ready: **{report['first_gap']}**")
    if report['problems']:
        lines += ['', 'Approved entries that would not publish:']
        lines += [f'- {day}: {reason}' for day, reason in report['problems'].items()]
    if report['unapproved']:
        lines += ['', 'Queued but not marked approved: ' + ', '.join(report['unapproved'])]
    lines += ['', 'To fix: add approved entries to `today-history-queue/manifest.json`, with each page '
              'built like `today-history-queue/2026-12-01.html`.']
    return '\n'.join(lines)


def fingerprint(report):
    state = {key: value for key, value in report.items() if key != 'today'}
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()[:16]


def render(report):
    return f"@{OWNER}\n\n{describe(report)}\n\n{MARKER}{fingerprint(report)} -->"


def find_warning(issues):
    """Only trust the issue this workflow opened; anyone can open issues on a public repository."""
    return next((x for x in issues if 'pull_request' not in x and x.get('title') == TITLE
                 and x.get('user', {}).get('login') == BOT), None)


def sync(report, api):
    """Open, update or close the single warning issue. Returns what was done."""
    found = None
    page = 1
    while not found:
        issues = api('GET', f'/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100&page={page}')
        found = find_warning(issues)
        if len(issues) < 100:
            break
        page += 1
    if needs_attention(report):
        body = render(report)
        if not found:
            api('POST', '/issues', {'title': TITLE, 'body': body, 'assignees': [OWNER]})
            return 'opened'
        if MARKER + fingerprint(report) in (found.get('body') or ''):
            return 'unchanged'
        api('POST', f"/issues/{found['number']}/comments", {'body': body})
        api('PATCH', f"/issues/{found['number']}", {'body': body})
        return 'updated'
    if found:
        api('POST', f"/issues/{found['number']}/comments",
            {'body': 'Resolved. The queue is healthy again.\n\n' + describe(report)})
        api('PATCH', f"/issues/{found['number']}", {'state': 'closed', 'state_reason': 'completed'})
        return 'closed'
    return 'healthy'


def github_api(repository, token):
    def call(method, path, payload=None):
        request = urllib.request.Request(
            f'https://api.github.com/repos/{repository}{path}', method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                     'Content-Type': 'application/json', 'User-Agent': 'FLH-Queue-Warning'})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    return call


def main():
    today = os.environ.get('FLH_TODAY') or datetime.now(ZoneInfo('America/New_York')).date().isoformat()
    threshold = int(os.environ.get('FLH_WARN_BELOW_DAYS') or WARN_BELOW_DAYS)
    data = json.loads((publish.ROOT / 'today-history-queue/manifest.json').read_text(encoding='utf-8'))
    report = inspect(data, today, publish.ROOT, threshold)
    text = describe(report)
    print(text)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as handle:
            handle.write('### History queue check\n' + text + '\n')
    if '--dry-run' in sys.argv:
        return
    result = sync(report, github_api(os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_TOKEN']))
    print('Warning issue:', result)


if __name__ == '__main__':
    main()
