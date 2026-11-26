import importlib.util
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class SmtpSetupTests(unittest.TestCase):
    def test_hidden_setup_preserves_other_settings_and_keeps_real_send_disabled(self):
        path = Path(__file__).resolve().parents[1] / 'deploy/configure-google-smtp.py'
        spec = importlib.util.spec_from_file_location('smtp_setup', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            envfile = Path(folder) / 'settings.env'
            envfile.write_text('SECRET_KEY=test-secret\nEMAIL_FROM=old@example.com\n')
            real_run = subprocess.run
            def remote_in_test(command, **kwargs):
                self.assertNotIn('abcdefghijklmnop', ' '.join(command))
                code = shlex.split(command[-1])[2].replace('/etc/adrock/gerador-certificados.env', str(envfile))
                return real_run([sys.executable, '-c', code], **kwargs)
            with patch.object(module.subprocess, 'run', side_effect=remote_in_test):
                result = module.configure('test@example.com', 'abcd efgh ijkl mnop')
            settings = dict(line.split('=', 1) for line in envfile.read_text().splitlines())
            self.assertEqual(settings['SECRET_KEY'], 'test-secret')
            self.assertEqual(settings['EMAIL_SMTP_PASSWORD'], 'abcdefghijklmnop')
            self.assertEqual(settings['EMAIL_FROM'], 'test@example.com')
            self.assertEqual(settings['EMAIL_SEND_ENABLED'], '0')
            self.assertEqual(settings['EMAIL_TRANSPORT'], 'simulated')
            self.assertEqual(envfile.stat().st_mode & 0o777, 0o600)
            self.assertNotIn('abcdefghijklmnop', result)
