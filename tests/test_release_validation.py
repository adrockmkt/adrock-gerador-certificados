"""End-to-end local release acceptance with synthetic participants and real PDFs."""
import io
import time
import unittest

import test_batch_generation as fixtures
from app.email_dispatches.worker import run_worker
from app.models import EmailDelivery


class ReleaseValidationTests(unittest.TestCase):
    def test_500_certificates_review_and_simulated_worker_preserve_every_attachment(self):
        fx = fixtures.BatchGenerationTests()
        fx.setUp()
        try:
            data = 'Nome,Sobrenome,Email\n' + ''.join(f'Pessoa{i},Teste,pessoa{i}@example.com\n' for i in range(500))
            upload = fx.client.post('/events/1/imports', data={'csrf_token': fx.token,
                'csv': (io.BytesIO(data.encode()), 'people.csv')}, content_type='multipart/form-data')
            self.assertEqual(upload.status_code, 302)
            self.assertEqual(fx.client.post('/imports/1/confirm', data={'csrf_token': fx.token,
                'first_col': 'Nome', 'last_col': 'Sobrenome', 'email_col': 'Email'}).status_code, 302)
            start = time.monotonic()
            self.assertEqual(fx.generate().status_code, 302)
            fx.client.post('/clients/1/email-templates', data={'csrf_token': fx.token, 'name': 'Teste de lote',
                'subject': 'Certificado {{evento}}', 'html': '<p>Olá {{nome_completo}}</p>'})
            page = fx.client.post('/batches/1/email/review', data={'csrf_token': fx.token,
                'template_id': '1', 'certificate_ids': [str(i) for i in range(1, 501)]})
            self.assertEqual(page.status_code, 200)
            import re
            token = re.search(rb'name="review_token" value="([^"]+)"', page.data).group(1).decode()
            self.assertEqual(fx.client.post('/batches/1/email/confirm', data={'csrf_token': fx.token,
                'confirmed': 'yes', 'review_token': token}).status_code, 302)
            from pypdf import PdfReader
            class ValidateTransport:
                name = 'simulated'
                count = 0
                def send(self, message):
                    number = self.count
                    if str(message['To']) != f'pessoa{number}@example.com':
                        raise AssertionError('Destinatário incorreto')
                    attachments = list(message.iter_attachments())
                    pdf = PdfReader(io.BytesIO(attachments[0].get_payload(decode=True)))
                    if f'Pessoa{number} Teste' not in pdf.pages[0].extract_text():
                        raise AssertionError('PDF de outra pessoa')
                    message.as_bytes().decode('ascii')
                    self.count += 1
            transport = ValidateTransport()
            simulated_clock = [1000.0]
            def advance(seconds):
                simulated_clock[0] += seconds
            result = run_worker(fx.app, transport=transport, now=lambda: simulated_clock[0], sleep=advance)
            self.assertEqual(result['simulated'], 500)
            self.assertEqual(transport.count, 500)
            with fx.app.extensions['db_sessionmaker']() as db:
                self.assertEqual(db.query(EmailDelivery).filter_by(status='simulated').count(), 500)
            self.assertGreaterEqual(simulated_clock[0], 1998)
            print(f'\nAcceptance500: certificates/messages=500; elapsed={time.monotonic()-start:.2f}s; pacing_clock={simulated_clock[0]-1000:.0f}s; real_emails=0')
        finally:
            fx.tearDown()
