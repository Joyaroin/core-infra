import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import registry_retention as job

NOW = datetime.now(timezone.utc)
DIGEST = 'f' * 64


def build(i, days=15, name='lab'):
    return dict(id=i, name=name, type='container', version=f'{i:040x}',
                created_at=(NOW - timedelta(days=days)).isoformat())


class RetentionTest(unittest.TestCase):
    def test_only_old_commit_tags_outside_five_newest_per_project(self):
        images = [build(i) for i in range(7)] + [build(9, name='resume-agent'),
                  build(10, name='lab-ci'), dict(build(11), version='latest')]
        self.assertEqual([p['id'] for p in job.candidates(images, NOW)], [1, 0])
        self.assertEqual(job.candidates([build(i, 7) for i in range(9)], NOW), [])

    def test_preserve_spec_tags_and_running_digests(self):
        refs = [job.PREFIX + 'lab:' + build(0)['version'] + '@sha256:' + DIGEST]
        files = [{'name': 'manifest.json', 'sha256': DIGEST}]
        with patch.object(job, 'api', return_value=files):
            self.assertTrue(job.in_use(build(0), refs))
            self.assertTrue(job.in_use(build(1), refs))
            self.assertTrue(job.in_use(build(1), [job.PREFIX + 'lab@sha256:' + DIGEST]))
            self.assertFalse(job.in_use(build(1), [job.PREFIX + 'lab:' + build(0)['version']]))

    def test_missing_environment_blocks_deletion(self):
        with patch.object(job, 'kubectl', return_value=[]):
            with self.assertRaises(RuntimeError):
                job.live_images()

    def test_environment_change_aborts_before_delete(self):
        images = [build(i) for i in range(6)]
        with patch.object(job, 'inventory', return_value=images), \
             patch.object(job, 'live_images', side_effect=[set(), {'changed'}]), \
             patch.object(job, 'api', return_value=images[0]) as api:
            with self.assertRaises(RuntimeError):
                job.run(True)
            self.assertFalse(any('DELETE' in c.args for c in api.call_args_list))

    def test_dry_run_never_deletes(self):
        with patch.object(job, 'inventory', return_value=[build(i) for i in range(6)]), \
             patch.object(job, 'live_images', return_value=set()), patch.object(job, 'api') as api:
            job.run(False)
            api.assert_not_called()

    def test_retention_is_per_app_and_protected_build_survives(self):
        images = [build(i, name=app) for app in ('lab', 'resume-agent') for i in range(6)]
        refs = {job.PREFIX + 'lab:' + build(0)['version']}
        with patch.object(job, 'inventory', return_value=images), \
             patch.object(job, 'live_images', return_value=refs), \
             patch.object(job, 'api', return_value=images[6]) as api:
            job.run(True)
            self.assertEqual(api.call_count, 2)
            api.assert_called_with(job.package_path(images[6]), 'DELETE')

    def test_incomplete_pagination_blocks_cleanup(self):
        with patch.object(job, 'api', side_effect=[([build(0)], 2), ([], 2)]):
            with self.assertRaises(RuntimeError):
                job.inventory()

    def test_republished_tag_is_not_deleted(self):
        with patch.object(job, 'inventory', return_value=[build(i) for i in range(6)]), \
             patch.object(job, 'live_images', return_value=set()), \
             patch.object(job, 'api', return_value=build(0, days=1)) as api:
            with self.assertRaises(RuntimeError):
                job.run(True)
            self.assertEqual(api.call_count, 1)
