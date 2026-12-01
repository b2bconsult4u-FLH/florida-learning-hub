import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import publish_today_history as publish
import verify_today_history as verification

class PublicationTests(unittest.TestCase):
    def test_narrative_minimum_excludes_headings_citations_and_classroom_material(self):
        article = '<h1>Outside title</h1><section id="historical-narrative"><h2>Many heading words here</h2><p>One two three<sup>[1]</sup> four five.</p></section><section id="classroom-connection">' + ('Classroom ' * 1000) + '</section>'
        self.assertEqual(publish.narrative_word_count(article), 5)
        item = {'editorial_requirements': {'minimum_narrative_words': 1000}}
        with self.assertRaisesRegex(ValueError, 'minimum is 1000'):
            publish.validate_editorial(item, article)
        publish.validate_editorial(item, '<section id="historical-narrative"><p>' + ('History ' * 1000) + '</p></section>')

    def test_editorial_requirements_are_scoped_and_check_classroom_components(self):
        publish.validate_editorial({}, 'Existing approved article remains valid')
        with self.assertRaisesRegex(ValueError, 'Classroom resource missing'):
            publish.validate_editorial({'editorial_requirements': {'classroom_resources': True}}, '<section id="classroom-connection">Glossary</section>')

    def test_retries_and_next_day_preserve_structure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            queue = root / 'today-history-queue'
            queue.mkdir()
            entries = []
            for day in ('01', '02'):
                item = dict(publish_date='2026-10-' + day, display_date='October ' + str(int(day)), status='Approved for Publication', title='Story ' + day, summary='Summary', link_title='Story', staged_file=day + '.html', live_file='today-' + day + '.html')
                entries.append(item)
                (queue / item['staged_file']).write_text('approved ' + day)
            (queue / 'manifest.json').write_text(json.dumps({'entries': entries}))
            (root / 'index.html').write_text('<main><div class="panel"><div class="kicker">Today in Florida History · Yesterday</div><h2>Old</h2></div><section>Keep</section></main>')
            (root / 'today-in-florida-history.html').write_text('<section class="article"><p>Keep archive</p></section>')
            with patch.object(publish, 'ROOT', root), patch.dict(os.environ, FLH_TODAY='2026-10-01'):
                publish.main()
                before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
                publish.main()
                self.assertEqual(before, {p: p.read_bytes() for p in root.rglob('*') if p.is_file()})
            with patch.object(publish, 'ROOT', root), patch.dict(os.environ, FLH_TODAY='2026-10-02'):
                publish.main()
            home = (root / 'index.html').read_text()
            self.assertNotIn('Story 01', home)
            self.assertIn('Story 02', home)
            self.assertEqual(home.count('<div'), home.count('</div>'))
            self.assertIn('<section>Keep</section>', home)
            archive = (root / 'today-in-florida-history.html').read_text()
            self.assertEqual(archive.count('href="today-01.html"'), 1)
            self.assertEqual(archive.count('href="today-02.html"'), 1)

    def test_approval_and_date_gate(self):
        item = dict(publish_date='2026-10-02', status='Draft')
        self.assertIsNone(publish.due_item({'entries': [item]}, '2026-10-02'))
        item['status'] = 'Approved for Publication'
        self.assertIsNone(publish.due_item({'entries': [item]}, '2026-10-01'))
        with self.assertRaises(ValueError):
            publish.due_item({'entries': [item, item]}, '2026-10-02')

    def test_verifier_rejects_stale_or_failed_pages(self):
        item = dict(title='New', display_date='October 2', live_file='today-new.html')
        self.assertEqual(len(verification.verify(item, lambda url: 'stale')), 4)
        bodies = {url: '\n'.join(needles) for _, url, needles in verification.checks(item)}
        self.assertEqual(verification.verify(item, bodies.__getitem__), [])

    def test_missing_queue_entry_fails_without_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'today-history-queue').mkdir()
            manifest = root / 'today-history-queue/manifest.json'
            manifest.write_text(json.dumps({'entries': []}))
            before = manifest.read_bytes()
            with patch.object(publish, 'ROOT', root), patch.dict(os.environ, FLH_TODAY='2026-10-12'):
                with self.assertRaisesRegex(ValueError, 'No approved entry due'):
                    publish.main()
            self.assertEqual(before, manifest.read_bytes())
            self.assertEqual(list(root.glob('*.html')), [])

    def test_verifier_accepts_escaped_apostrophe_in_title(self):
        item = dict(title="Florida's Story", display_date='October 8', live_file='today-story.html')
        bodies = {url: '\n'.join(needles).replace("'", '&#x27;') for _, url, needles in verification.checks(item)}
        self.assertEqual(verification.verify(item, bodies.__getitem__), [])

    def test_associated_image_cannot_be_replaced_with_source_link_only(self):
        item = {'images': [{'src': 'https://example.test/photo.jpg', 'credit': 'State Archives', 'source_url': 'https://example.test/record'}]}
        with self.assertRaisesRegex(ValueError, 'must be embedded'):
            publish.validate_images(item, '<a href="https://example.test/record">State Archives</a>')
        publish.validate_images(item, '<figure><img src="https://example.test/photo.jpg" alt="Candidate campaigning"><figcaption>State Archives <a href="https://example.test/record">Source</a></figcaption></figure>')
        with self.assertRaisesRegex(ValueError, 'credit/source missing'):
            publish.validate_images(item, '<img src="https://example.test/photo.jpg" alt="Candidate">')

    def test_verifier_rejects_article_without_expected_image(self):
        item = dict(title='New', display_date='October 13', live_file='today-new.html', images=[dict(src='assets/photo.jpg', credit='Archives', source_url='https://example.test/record')])
        bodies = {url: '\n'.join(needles) for _, url, needles in verification.checks(item)}
        self.assertEqual(verification.verify(item, bodies.__getitem__), [])
        bodies['https://floridalearninghub.org/today-new.html'] = '<h1>New</h1>'
        self.assertEqual(verification.verify(item, bodies.__getitem__), ['article: expected publication content missing'])

    def test_new_pages_must_be_complete(self):
        item = dict(publish_date='2026-12-02')
        with self.assertRaisesRegex(ValueError, 'Staged page is incomplete'):
            publish.validate_page(item, '<html><head></head><body></body></html>')
        publish.validate_page(item, 'name="viewport" name="description" style.css id="primary-nav" href="privacy-and-your-data.html"')
        publish.validate_page(dict(publish_date='2026-10-01'), 'older entry')

    def test_head_completion_adds_preview_image_once(self):
        item = dict(images=[dict(src='assets/history/photo.jpg')])
        page = '<html><head><meta name="twitter:card" content="summary"></head><body></body></html>'
        done = publish.complete_head(item, page)
        self.assertIn('property="og:image" content="https://floridalearninghub.org/assets/history/photo.jpg"', done)
        self.assertIn('rel="icon"', done)
        self.assertIn('summary_large_image', done)
        self.assertEqual(publish.complete_head(item, done), done)

    def test_terms_link_is_added_to_the_footer_once(self):
        privacy = '<a href="privacy-and-your-data.html">Privacy &amp; Your Data</a>'
        page = f'<p>{privacy}</p><footer>{privacy}</footer>'
        linked = publish.add_terms_link(page)
        self.assertEqual(linked.count('terms-and-conditions.html'), 1)
        self.assertIn('terms-and-conditions.html', linked.split('<footer')[1])
        self.assertEqual(publish.add_terms_link(linked), linked)
        self.assertEqual(publish.add_terms_link(privacy), privacy)

    def test_new_pages_carry_the_owner_notice_and_a_plain_footer(self):
        item = dict(publish_date='2027-01-02')
        page = '<main><article><p>Story</p></article></main><footer><div>© 2026 Florida Learning Hub · Motto</div></footer>'
        done = publish.apply_ownership(item, page)
        self.assertIn('© 2027 Wm. E. McMullen II</p></main>', done)
        self.assertIn('<div>Florida Learning Hub · Motto</div>', done)
        self.assertEqual(publish.apply_ownership(item, done), done)
        credited = page.replace('<p>Story</p>', '<p>© 2026 Florida Learning Hub. All rights reserved.</p>')
        self.assertEqual(publish.apply_ownership(item, credited).count('Wm. E. McMullen II'), 1)
        owned = page.replace('© 2026 Florida Learning Hub · Motto', '© 2026 Wm. E. McMullen II')
        self.assertEqual(publish.apply_ownership(item, owned), owned)

if __name__ == '__main__':
    unittest.main()
