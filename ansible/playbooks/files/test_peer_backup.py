import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import peer_backup as job


def archive(day):
    return f'vzdump-lxc-203-2026_12_{day:02}-03_30_01.tar.zst'


class BackupTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dump = self.root / 'dump'
        self.dump.mkdir()

    def test_export_denies_shell_writes_other_guests_and_partial_archives(self):
        for command in ['bash', 'rsync --server . ' + archive(1),
                        'hash ../' + archive(1), 'hash ' + archive(1) + '.part',
                        'hash ' + archive(1).replace('203', '201'), 'hash x; whoami']:
            with self.subTest(command=command), self.assertRaises(ValueError):
                job.export(self.dump, '203', command)

    def test_wrong_checksum_keeps_last_good_copy(self):
        old = self.dump / archive(1)
        old.touch()
        part = self.root / 'partial'
        part.write_bytes(b'bad')
        with self.assertRaises(ValueError):
            job.publish(part, self.dump / archive(2), '0' * 64)
        self.assertTrue(old.exists())
        self.assertFalse((self.dump / archive(2)).exists())

    def test_prune_only_verified_older_and_unprotected(self):
        for day in range(1, 6):
            part = self.root / 'partial'
            part.write_bytes(b'good')
            job.publish(part, self.dump / archive(day), hashlib.sha256(b'good').hexdigest())
        (self.dump / (archive(1) + '.protected')).touch()
        (self.dump / archive(0)).touch()  # unmanaged
        job.prune(self.dump, '203', 2)
        self.assertEqual(sorted(job.archives(self.dump, '203')), [archive(i) for i in [0, 1, 4, 5]])

    def test_no_fallback_to_root_disk(self):
        with mock.patch.object(Path, 'is_mount', return_value=False), self.assertRaises(RuntimeError):
            job.mounted(self.root)

    def test_full_pool_refuses_transfer(self):
        with self.assertRaises(RuntimeError):
            job.check_space(12, 20, 100, 85)
        with self.assertRaises(RuntimeError):
            job.check_space(12, 10, 100, 10)

    def test_failure_mail_is_rate_limited(self):
        marker = self.root / 'reported'
        with mock.patch.object(job.subprocess, 'check_output', return_value=b'{"email":"test@example.org"}'), \
             mock.patch.object(job.subprocess, 'run') as mail:
            job.notify(marker)
            job.notify(marker)
            self.assertEqual(mail.call_count, 1)
            self.assertIn('test@example.org', mail.call_args.args[0])

    def test_interrupted_pull_never_prunes(self):
        previous = self.dump / archive(1)
        previous.write_bytes(b'original')
        with mock.patch.object(job, 'INCOMING', self.root), \
             mock.patch.object(job, 'mounted', return_value=self.dump), \
             mock.patch.object(job, 'pool', return_value=(100, 1)), \
             mock.patch.object(job.subprocess, 'check_output', return_value=job.json.dumps({archive(2): 6})), \
             mock.patch.object(job.subprocess, 'run', side_effect=OSError('peer down')), \
             mock.patch.object(job, 'prune') as prune:
            with self.assertRaises(OSError):
                job.pull('peer', '203')
            prune.assert_not_called()
        self.assertEqual(previous.read_bytes(), b'original')
