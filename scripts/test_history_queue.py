#!/usr/bin/env python3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import check_history_queue as queue

COMPLETE = 'name="viewport" name="description" style.css id="primary-nav" href="privacy-and-your-data.html"'


class QueueWarningTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'today-history-queue').mkdir()

    def data(self, days, page=COMPLETE, status=queue.APPROVED, start=date(2026, 12, 2)):
        entries = []
        for offset in range(days):
            day = (start + timedelta(days=offset)).isoformat()
            (self.root / 'today-history-queue' / f'{day}.html').write_text(page)
            entries.append(dict(publish_date=day, status=status, staged_file=f'{day}.html',
                                live_file=f'today-{day}.html'))
        return {'entries': entries}

    def inspect(self, data, today='2026-12-02'):
        return queue.inspect(data, today, self.root)

    def fake_api(self, issues):
        calls = []

        def api(method, path, payload=None):
            calls.append((method, path, payload))
            return issues if method == 'GET' else {}
        return api, calls

    def test_full_month_is_healthy(self):
        report = self.inspect(self.data(30))
        self.assertEqual(report['days_covered'], 29)
        self.assertFalse(queue.needs_attention(report))

    def test_warns_when_fewer_than_seven_days_remain(self):
        self.assertFalse(queue.needs_attention(self.inspect(self.data(8))))
        report = self.inspect(self.data(7))
        self.assertEqual(report['days_covered'], 6)
        self.assertTrue(queue.needs_attention(report))

    def test_missing_today_and_empty_queue(self):
        report = self.inspect({'entries': []})
        self.assertFalse(report['today_ready'])
        self.assertEqual(report['first_gap'], '2026-12-03')
        self.assertTrue(queue.needs_attention(report))

    def test_gap_and_unapproved_entries_do_not_count(self):
        data = self.data(30)
        data['entries'][3]['status'] = 'Draft'
        report = self.inspect(data)
        self.assertEqual(report['days_covered'], 2)
        self.assertEqual(report['unapproved'], ['2026-12-05'])

    def test_incomplete_page_is_reported_before_publication_day(self):
        data = self.data(30)
        (self.root / 'today-history-queue/2026-12-20.html').write_text('<html></html>')
        report = self.inspect(data)
        self.assertIn('Staged page is incomplete', report['problems']['2026-12-20'])
        self.assertTrue(queue.needs_attention(report))

    def test_missing_page_and_duplicate_date(self):
        data = self.data(10)
        (self.root / 'today-history-queue/2026-12-04.html').unlink()
        data['entries'].append(dict(data['entries'][5]))
        report = self.inspect(data)
        self.assertIn('missing', report['problems']['2026-12-04'])
        self.assertIn('more than one', report['problems']['2026-12-07'])

    def test_opens_once_then_stays_quiet_until_state_changes(self):
        report = self.inspect(self.data(3))
        api, calls = self.fake_api([])
        self.assertEqual(queue.sync(report, api), 'opened')
        self.assertEqual(calls[-1][2]['assignees'], [queue.OWNER])
        existing = dict(number=9, title=queue.TITLE, user={'login': queue.BOT}, body=calls[-1][2]['body'])
        api, calls = self.fake_api([existing])
        self.assertEqual(queue.sync(report, api), 'unchanged')
        self.assertEqual([c[0] for c in calls], ['GET'])
        later = self.inspect(self.data(3), '2026-12-03')
        self.assertEqual(queue.sync(later, api), 'updated')

    def test_closes_when_queue_is_restored(self):
        api, calls = self.fake_api([dict(number=9, title=queue.TITLE, user={'login': queue.BOT}, body='')])
        self.assertEqual(queue.sync(self.inspect(self.data(30)), api), 'closed')
        self.assertEqual(calls[-1][2]['state'], 'closed')

    def test_ignores_look_alike_issue_from_another_account(self):
        api, calls = self.fake_api([dict(number=1, title=queue.TITLE, user={'login': 'someone'}, body='')])
        self.assertEqual(queue.sync(self.inspect(self.data(2)), api), 'opened')


if __name__ == '__main__':
    unittest.main()
