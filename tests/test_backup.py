import io
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path


class BackupTests(unittest.TestCase):
    def test_archive_restore_is_private_and_preserves_database_and_files(self):
        from app.backup import archive_data, verify_backup
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / 'data'
            (data / 'private').mkdir(parents=True)
            with sqlite3.connect(data / 'certificates.sqlite3') as db:
                db.execute('CREATE TABLE example (id INTEGER, value TEXT)')
                db.execute("INSERT INTO example VALUES (1, 'fictitious')")
                db.execute('CREATE TABLE certificates (file_key TEXT, status TEXT)')
                db.execute("INSERT INTO certificates VALUES ('example.pdf', 'completed')")
            (data / 'private/example.pdf').write_bytes(b'%PDF-fictitious')
            archive = archive_data(data, root / 'backups')
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
            result = verify_backup(archive, root / 'restore')
            self.assertEqual(result['integrity'], 'ok')
            restored = root / 'restore/gerador-certificados'
            self.assertEqual((restored / 'private/example.pdf').read_bytes(), b'%PDF-fictitious')
            with sqlite3.connect(restored / 'certificates.sqlite3') as db:
                self.assertEqual(db.execute('SELECT value FROM example').fetchone()[0], 'fictitious')
            with self.assertRaises(ValueError):
                verify_backup(archive, root / 'restore')

    def test_rejects_traversal_symlinks_and_invalid_database(self):
        from app.backup import verify_backup
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, name in enumerate(['../escape', '/tmp/escape', 'gerador-certificados/link', 'gerador-certificados/certificates.sqlite3']):
                archive = root / f'bad{index}.tar.gz'
                with tarfile.open(archive, 'w:gz') as output:
                    entry = tarfile.TarInfo(name)
                    if name.endswith('link'):
                        entry.type, entry.linkname = tarfile.SYMTYPE, '/etc/passwd'
                        output.addfile(entry)
                    else:
                        entry.size = 3
                        output.addfile(entry, io.BytesIO(b'bad'))
                with self.subTest(name=name), self.assertRaises(ValueError):
                    verify_backup(archive, root / f'restore{index}')
            self.assertFalse((root / 'escape').exists())

    def test_archive_refuses_active_worker_and_symlinks(self):
        import fcntl
        from app.backup import archive_data
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / 'data'
            data.mkdir()
            with sqlite3.connect(data / 'certificates.sqlite3') as db:
                db.execute('CREATE TABLE example (id INTEGER)')
            with (data / 'certificates.email-worker.lock').open('a+b') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(ValueError):
                    archive_data(data, root / 'backup')
            (data / 'link').symlink_to(root / 'outside')
            with self.assertRaises(ValueError):
                archive_data(data, root / 'backup')
