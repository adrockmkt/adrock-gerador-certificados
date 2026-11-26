import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class UpdateServiceTests(unittest.TestCase):
    def test_waits_for_readiness_and_rollback_preserves_service_readability(self):
        source = Path(__file__).resolve().parents[1]
        for healthy in (True, False):
            with self.subTest(healthy=healthy), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                for name in ['bin', 'app/app', 'app/tests', 'app/deploy', 'app/.venv/bin', 'data']:
                    (root / name).mkdir(parents=True, exist_ok=True)
                for name in ['update-vps.sh', 'wait-vps.sh']:
                    candidate = source / 'deploy' / name
                    if candidate.exists():
                        shutil.copyfile(candidate, root / 'app/deploy' / name)
                (root / 'app/deploy/backup-vps.sh').write_text('#!/bin/sh\nexit 0\n')
                envfile = root / 'app.env'
                envfile.write_text('SECRET_KEY=test-only\n')
                commands = {
                    'id': '#!/bin/sh\necho 0\n',
                    'git': '#!/bin/sh\ncase "$3" in rev-parse) printf "%040d\\n" 0;; checkout) echo "$5" >> "$CALL_LOG"; echo code > "$CERTGEN_APP_DIR/app/__init__.py"; chmod 600 "$CERTGEN_APP_DIR/app/__init__.py";; esac\n',
                    'systemctl': '#!/bin/sh\nif [ "$1" = "is-active" ] && [ "$3" != "gerador-certificados.service" ]; then exit 1; fi\nexit 0\n',
                    'runuser': '#!/bin/sh\nexit 0\n', 'chown': '#!/bin/sh\nexit 0\n',
                    'sleep': '#!/bin/sh\nexit 0\n',
                    'curl': '#!/bin/sh\nif [ ! -f "$CURL_MARK" ]; then touch "$CURL_MARK"; exit 7; fi\nif [ "$HEALTHY" = 1 ]; then echo 200; else exit 7; fi\n',
                }
                for name, content in commands.items():
                    path = root / 'bin' / name
                    path.write_text(content); path.chmod(0o700)
                python = root / 'app/.venv/bin/python'
                python.write_text('#!/bin/sh\nexit 0\n'); python.chmod(0o700)
                env = dict(os.environ, PATH=str(root / 'bin') + os.pathsep + os.environ['PATH'],
                    CERTGEN_APP_DIR=str(root / 'app'), CERTGEN_ENV_FILE=str(envfile), CERTGEN_DATA_DIR=str(root / 'data'),
                    CALL_LOG=str(root / 'calls'), CURL_MARK=str(root / 'curl'), HEALTHY='1' if healthy else '0',
                    CERTGEN_READY_ATTEMPTS='3', CERTGEN_READY_DELAY='0')
                result = subprocess.run(['bash', str(root / 'app/deploy/update-vps.sh'), '1' * 40],
                                        env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, healthy, result.stderr)
                calls = (root / 'calls').read_text().splitlines()
                self.assertEqual(calls[-1], '1' * 40 if healthy else '0' * 40)
                self.assertTrue((root / 'app/app/__init__.py').stat().st_mode & 0o004)
