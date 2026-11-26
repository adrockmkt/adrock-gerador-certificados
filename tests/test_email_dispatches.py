import hashlib
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pathlib import Path

from app import create_app
from app.auth.service import create_admin
from app.models import Certificate, Client, CsvImport, EmailTemplate, Event, GenerationBatch, Participant, PdfTemplate, TemplateVersion


class EmailDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test-only',
            'DATABASE_URL': f'sqlite:///{self.root}/db.sqlite3', 'PRIVATE_STORAGE_DIR': str(self.root / 'private')})
        create_admin(self.app, 'admin', 'test-password-123')
        self.client = self.app.test_client()
        self.client.get('/login')
        with self.client.session_transaction() as session:
            token = session['csrf_token']
        self.client.post('/login', data={'csrf_token': token, 'username': 'admin', 'password': 'test-password-123'})
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.token = session['csrf_token']
        with self.app.extensions['db_sessionmaker']() as db:
            db.add_all([Client(id=1, name='Cliente A'), Client(id=2, name='Cliente B'),
                Event(id=1, client_id=1, title='Curso A'), Event(id=2, client_id=2, title='Curso B'),
                PdfTemplate(id=1, name='PDF', file_key='source.pdf', sha256='x', page_width_pt=842, page_height_pt=595),
                TemplateVersion(id=1, template_id=1, number=1, fields=[]),
                CsvImport(id=1, event_id=1, file_key='unused.csv', headers=[]),
                GenerationBatch(id=1, event_id=1, template_version_id=1, request_key='a', status='completed', success_count=3),
                GenerationBatch(id=2, event_id=2, template_version_id=1, request_key='b', status='completed'),
                EmailTemplate(id=1, client_id=1, name='Modelo A', subject='Certificado {{evento}}', html='<p>Olá {{nome_completo}} de {{cliente}}</p>'),
                EmailTemplate(id=2, client_id=2, name='Modelo B', subject='Outro', html='<p>Outro</p>')])
            for pid, email in [(1, 'ana@example.com'), (2, 'bia@example.com'), (3, None)]:
                db.add(Participant(id=pid, event_id=1, import_id=1, source_row=pid+1, first_name=['Ana', 'Bia', 'Cris'][pid-1], last_name='Silva', email=email))
                key = f'generated/1/{pid}.pdf'
                file = self.root / 'private' / key
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(f'%PDF-1.4 participant {pid}'.encode())
                db.add(Certificate(id=pid, batch_id=1, participant_id=pid, status='completed', file_key=key))
            db.commit()

    def tearDown(self):
        self.app.extensions['db_engine'].dispose()
        self.temp.cleanup()

    def review(self, ids=('1', '2'), template='1'):
        return self.client.post('/batches/1/email/review', data={
            'csrf_token': self.token, 'template_id': template, 'certificate_ids': list(ids)})

    def review_token(self, response):
        self.assertEqual(response.status_code, 200, response.data[:300])
        return re.search(rb'name="review_token" value="([^"]+)"', response.data).group(1).decode()

    def confirm(self, token, **extra):
        return self.client.post('/batches/1/email/confirm', data={
            'csrf_token': self.token, 'review_token': token, 'confirmed': 'yes', **extra})

    def test_review_confirm_snapshot_and_repeat_do_not_duplicate(self):
        page = self.client.get('/batches/1/email')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Sem e-mail'.encode(), page.data)
        self.assertNotIn(b'Modelo B', page.data)
        review = self.review()
        self.assertIn(b'ana@example.com', review.data)
        token = self.review_token(review)
        response = self.confirm(token)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.confirm(token).location, response.location)
        from app.models import EmailDelivery, EmailDispatch
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.query(EmailDispatch).count(), 1)
            deliveries = db.query(EmailDelivery).order_by(EmailDelivery.id).all()
            self.assertEqual([d.recipient for d in deliveries], ['ana@example.com', 'bia@example.com'])
            self.assertEqual([d.certificate_id for d in deliveries], [1, 2])
            self.assertEqual(deliveries[0].subject, 'Certificado Curso A')
            self.assertIn('Ana Silva', deliveries[0].html)
            self.assertNotIn('Bia', deliveries[0].html)
            self.assertEqual(deliveries[0].pdf_sha256, hashlib.sha256(b'%PDF-1.4 participant 1').hexdigest())
            db.get(EmailTemplate, 1).html = '<p>Alterado</p>'
            db.get(Participant, 1).email = 'changed@example.com'
            db.commit()
            self.assertEqual(db.get(EmailDelivery, 1).recipient, 'ana@example.com')
            self.assertIn('Ana Silva', db.get(EmailDelivery, 1).html)
        history = self.client.get(response.location)
        self.assertIn(b'ana@example.com', history.data)
        self.assertIn('Pendente'.encode(), history.data)

    def test_remaining_certificates_can_form_another_dispatch_without_requeueing_first(self):
        first = self.confirm(self.review_token(self.review(ids=('1',))))
        self.assertEqual(first.status_code, 302)
        self.assertEqual(self.review(ids=('1',)).status_code, 400)
        second = self.confirm(self.review_token(self.review(ids=('2',))))
        self.assertEqual(second.status_code, 302)
        self.assertNotEqual(first.location, second.location)
        from app.models import EmailDelivery
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.query(EmailDelivery).count(), 2)

    def test_overlapping_reviews_cannot_enqueue_the_same_certificate_twice(self):
        group = self.review_token(self.review())
        single = self.review_token(self.review(ids=('1',)))
        self.assertEqual(self.confirm(single).status_code, 302)
        self.assertEqual(self.confirm(group).status_code, 409)
        from app.models import EmailDelivery
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.query(EmailDelivery).count(), 1)

    def test_requires_review_confirmation_csrf_and_valid_signed_token(self):
        self.assertEqual(self.confirm('forged').status_code, 400)
        token = self.review_token(self.review())
        self.assertEqual(self.client.post('/batches/1/email/confirm', data={'csrf_token': self.token, 'review_token': token}).status_code, 400)
        self.assertEqual(self.client.post('/batches/1/email/confirm', data={'review_token': token, 'confirmed': 'yes'}).status_code, 400)

    def test_concurrent_confirmations_create_only_one_dispatch(self):
        token = self.review_token(self.review())
        with self.client.session_transaction() as session:
            session_values = dict(session)
        def submit(_):
            client = self.app.test_client()
            with client.session_transaction() as session:
                session.update(session_values)
            return client.post('/batches/1/email/confirm', data={
                'csrf_token': self.token, 'review_token': token, 'confirmed': 'yes'}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(submit, range(2))), [302, 302])
        from app.models import EmailDelivery, EmailDispatch
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.query(EmailDispatch).count(), 1)
            self.assertEqual(db.query(EmailDelivery).count(), 2)

    def test_expired_review_and_review_for_another_batch_are_rejected(self):
        token = self.review_token(self.review())
        from app.email_dispatches.routes import signer
        with self.app.app_context():
            payload = signer().loads(token)
            with patch('itsdangerous.timed.TimestampSigner.get_timestamp', return_value=1):
                token = signer().dumps(payload)
        self.assertEqual(self.confirm(token).status_code, 400)
        token = self.review_token(self.review())
        response = self.client.post('/batches/2/email/confirm', data={
            'csrf_token': self.token, 'review_token': token, 'confirmed': 'yes'})
        self.assertEqual(response.status_code, 400)

    def test_cancel_requires_confirmation_and_preserves_nonpending_results(self):
        self.confirm(self.review_token(self.review()))
        url = '/email-dispatches/1/cancel'
        self.assertEqual(self.client.post(url, data={'csrf_token': self.token}).status_code, 400)
        self.assertEqual(self.client.post(url, data={'confirm': 'yes'}).status_code, 400)
        from app.models import EmailDelivery
        with self.app.extensions['db_sessionmaker']() as db:
            db.get(EmailDelivery, 1).status = 'accepted'
            db.commit()
        self.client.post(url, data={'csrf_token': self.token, 'confirm': 'yes'})
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual([d.status for d in db.query(EmailDelivery).order_by(EmailDelivery.id)], ['accepted', 'cancelled'])

    def test_rejects_wrong_client_template_missing_email_and_foreign_certificate(self):
        for ids, template in [(('1',), '2'), (('3',), '1'), (('999',), '1'), ((), '1'), (('1', '1'), '1')]:
            with self.subTest(ids=ids, template=template):
                self.assertEqual(self.review(ids, template).status_code, 400)
        with self.app.extensions['db_sessionmaker']() as db:
            db.get(Certificate, 2).batch_id = 2
            db.commit()
        self.assertEqual(self.review().status_code, 400)

    def test_changed_template_recipient_or_pdf_requires_new_review(self):
        for kind in ['template', 'recipient', 'pdf']:
            with self.subTest(kind=kind):
                token = self.review_token(self.review())
                with self.app.extensions['db_sessionmaker']() as db:
                    if kind == 'template':
                        db.get(EmailTemplate, 1).subject = 'Novo assunto'
                    elif kind == 'recipient':
                        db.get(Participant, 1).email = 'new@example.com'
                    else:
                        (self.root / 'private/generated/1/1.pdf').write_bytes(b'%PDF-1.4 changed')
                    db.commit()
                self.assertEqual(self.confirm(token).status_code, 409)

    def test_missing_or_outside_pdf_cannot_be_queued(self):
        (self.root / 'private/generated/1/1.pdf').unlink()
        self.assertEqual(self.review().status_code, 400)
        with self.app.extensions['db_sessionmaker']() as db:
            db.get(Certificate, 1).file_key = '../outside.pdf'
            db.commit()
        self.assertEqual(self.review().status_code, 400)

    def test_duplicate_addresses_require_explicit_acknowledgement(self):
        with self.app.extensions['db_sessionmaker']() as db:
            db.get(Participant, 2).email = 'ana@example.com'
            db.commit()
        page = self.review()
        token = self.review_token(page)
        self.assertIn('E-mails repetidos'.encode(), page.data)
        self.assertEqual(self.confirm(token).status_code, 400)
        self.assertEqual(self.confirm(token, confirm_duplicates='yes').status_code, 302)

    def test_pending_queue_blocks_deletion_and_cancellation_releases_it(self):
        token = self.review_token(self.review())
        self.confirm(token)
        for url in ['/certificates/1/delete', '/batches/1/delete', '/events/1/delete', '/clients/1/delete']:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, data={'csrf_token': self.token, 'confirm': 'yes'}).status_code, 409)
        self.assertTrue((self.root / 'private/generated/1/1.pdf').exists())
        self.assertEqual(self.client.post('/email-dispatches/1/cancel', data={'csrf_token': self.token, 'confirm': 'yes'}).status_code, 302)
        self.assertEqual(self.client.post('/batches/1/delete', data={'csrf_token': self.token, 'confirm': 'yes'}).status_code, 302)

    def test_routes_and_history_are_private(self):
        self.client.post('/logout', data={'csrf_token': self.token})
        for url in ['/batches/1/email', '/email-dispatches/1']:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.review().status_code, 302)
