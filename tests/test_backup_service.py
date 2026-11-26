import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class BackupServiceTests(unittest.TestCase):
    def test_stops_and_restores_all_active_units_even_if_backup_fails(self):
        source = Path(__file__).resolve().parents[1]
        for valid in (True, False):
            with self.subTest(valid=valid), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                for name in ['bin', 'app/.venv/bin', 'app/app', 'data', 'backups']:
                    (root / name).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / 'app/backup.py', root / 'app/app/backup.py')
                (root / 'app/.venv/bin/python').symlink_to(sys.executable)
                with sqlite3.connect(root / 'data/certificates.sqlite3') as db:
                    db.execute('CREATE TABLE example (id INTEGER)')
                if not valid:
                    (root / 'data/link').symlink_to(root / 'outside')
                for name, content in {
                    'id': '#!/bin/sh\necho 0\n',
                    'install': '#!/bin/sh\nmkdir -p "$CERTGEN_ARCHIVE_DIR"\n',
                    'systemctl': '#!/bin/sh\nif [ "$1" = "show" ]; then echo activating; exit 0; fi\nif [ "$1" = "is-active" ]; then if [ "$3" = "gerador-certificados-email.service" ]; then exit 3; else exit 0; fi; fi\necho "$1 $2" >> "$CALL_LOG"\n',
                }.items():
                    file = root / 'bin' / name
                    file.write_text(content)
                    file.chmod(0o700)
                env = dict(os.environ, PATH=str(root / 'bin') + os.pathsep + os.environ['PATH'],
                           CALL_LOG=str(root / 'calls'), CERTGEN_APP_DIR=str(root / 'app'),
                           CERTGEN_DATA_DIR=str(root / 'data'), CERTGEN_ARCHIVE_DIR=str(root / 'backups'))
                result = subprocess.run(['bash', str(source / 'deploy/backup-vps.sh')], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, valid, result.stderr)
                self.assertEqual((root / 'calls').read_text().splitlines(), [
                    'stop gerador-certificados-email.timer', 'stop gerador-certificados-email.service',
                    'stop gerador-certificados.service', 'start gerador-certificados.service',
                    'start gerador-certificados-email.service', 'start gerador-certificados-email.timer'])
