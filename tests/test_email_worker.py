import smtplib
import unittest
from unittest.mock import patch

import test_email_dispatches as fixtures


class Clock:
    def __init__(self):
        self.value = 1000.0
        self.waits = []
    def now(self):
        return self.value
    def sleep(self, seconds):
        self.waits.append(seconds)
        self.value += seconds


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.EmailDispatchTests()
        self.fx.setUp()
        self.app = self.fx.app
        self.fx.confirm(self.fx.review_token(self.fx.review()))
        self.clock = Clock()

    def tearDown(self):
        self.fx.tearDown()

    def run_queue(self, transport=None, limit=500):
        from app.email_dispatches.worker import run_worker
        return run_worker(self.app, transport=transport, limit=limit, now=self.clock.now, sleep=self.clock.sleep)

    def test_simulated_messages_have_correct_recipient_and_pdf_without_real_delivery(self):
        from app.email_dispatches.transport import SimulationTransport
        from app.models import EmailDelivery, EmailAttempt
        transport = SimulationTransport()
        result = self.run_queue(transport)
        self.assertEqual(result['simulated'], 2)
        self.assertEqual(len(transport.messages), 2)
        for index, message in enumerate(transport.messages, 1):
            # Portuguese text must not require SMTPUTF8/8BITMIME support.
            message.as_bytes().decode('ascii')
            self.assertEqual(str(message['To']), ['ana@example.com', 'bia@example.com'][index-1])
            self.assertNotIn('Bcc', message)
            self.assertEqual(list(message.iter_attachments())[0].get_payload(decode=True), f'%PDF-1.4 participant {index}'.encode())
            self.assertIn(['Ana Silva', 'Bia Silva'][index-1], message.get_body(preferencelist=('html',)).get_content())
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual([d.status for d in db.query(EmailDelivery).order_by(EmailDelivery.id)], ['simulated', 'simulated'])
            self.assertEqual(db.query(EmailAttempt).count(), 2)
        self.assertGreaterEqual(sum(self.clock.waits), 2)
        self.run_queue(transport)
        self.assertEqual(len(transport.messages), 2)

    def test_changed_pdf_is_failed_before_transport_and_other_recipient_continues(self):
        from app.email_dispatches.transport import SimulationTransport
        from app.models import EmailDelivery
        (self.fx.root / 'private/generated/1/1.pdf').write_bytes(b'%PDF changed')
        transport = SimulationTransport()
        self.run_queue(transport)
        self.assertEqual(len(transport.messages), 1)
        self.assertEqual(str(transport.messages[0]['To']), 'bia@example.com')
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).status, 'failed')

    def test_temporary_rejection_is_deferred_and_limited(self):
        from app.email_dispatches.transport import SendFailure
        from app.models import EmailDelivery
        class Rejected:
            name = 'simulated'
            def send(self, message):
                raise SendFailure('temporary', 'temporary_refusal')
        for _ in range(3):
            self.run_queue(Rejected())
            self.clock.value += 600
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).status, 'failed')
            self.assertEqual(db.get(EmailDelivery, 1).attempts, 3)

    def test_uncertain_result_and_abandoned_claim_are_never_automatically_retried(self):
        from app.email_dispatches.transport import SendFailure, SimulationTransport
        from app.models import EmailDelivery
        class Disconnected:
            name = 'simulated'
            def send(self, message):
                raise SendFailure('uncertain', 'connection_lost')
        self.run_queue(Disconnected(), limit=1)
        with self.app.extensions['db_sessionmaker']() as db:
            db.get(EmailDelivery, 2).status = 'processing'
            db.commit()
        transport = SimulationTransport()
        self.run_queue(transport)
        self.assertEqual(transport.messages, [])
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual([d.status for d in db.query(EmailDelivery).order_by(EmailDelivery.id)], ['uncertain', 'uncertain'])

    def test_interrupted_worker_records_real_claim_as_uncertain_after_restart(self):
        from app.email_dispatches.transport import SimulationTransport
        from app.models import EmailAttempt, EmailDelivery
        class Interrupted:
            name = 'simulated'
            def send(self, message):
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_queue(Interrupted(), limit=1)
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).status, 'processing')
            self.assertEqual(db.query(EmailAttempt).filter_by(delivery_id=1).one().status, 'processing')
        transport = SimulationTransport()
        result = self.run_queue(transport)
        self.assertEqual(result['recovered_uncertain'], 1)
        self.assertEqual([str(m['To']) for m in transport.messages], ['bia@example.com'])
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).status, 'uncertain')
            self.assertEqual(db.query(EmailAttempt).filter_by(delivery_id=1).one().status, 'uncertain')

    def test_temporary_retry_preserves_message_identity_and_original_sender(self):
        from app.email_dispatches.transport import SendFailure
        class OnceRejected:
            name = 'simulated'
            def __init__(self):
                self.messages = []
            def send(self, message):
                self.messages.append(message)
                if len(self.messages) == 1:
                    raise SendFailure('temporary', 'smtp_refused')
        transport = OnceRejected()
        self.app.config['EMAIL_FROM'] = 'first@example.com'
        self.run_queue(transport, limit=1)
        self.clock.value += 600
        self.app.config['EMAIL_FROM'] = 'second@example.com'
        self.run_queue(transport, limit=1)
        self.assertEqual(str(transport.messages[1]['From']), 'first@example.com')
        self.assertEqual(transport.messages[0]['Message-ID'], transport.messages[1]['Message-ID'])

    def test_lock_and_rate_limit_survive_separate_worker_invocations(self):
        from app.email_dispatches.worker import worker_lock
        from app.email_dispatches.transport import SimulationTransport
        with worker_lock(self.app), self.assertRaises(ValueError):
            self.run_queue(SimulationTransport())
        self.run_queue(SimulationTransport(), limit=1)
        self.run_queue(SimulationTransport(), limit=1)
        self.assertGreaterEqual(sum(self.clock.waits), 2)

    def test_smtp_requires_enable_flag_and_explicit_cli_confirmation(self):
        self.app.config.update(EMAIL_TRANSPORT='smtp', EMAIL_SEND_ENABLED=False)
        result = self.app.test_cli_runner().invoke(args=['process-email-queue'])
        self.assertNotEqual(result.exit_code, 0)
        self.app.config['EMAIL_SEND_ENABLED'] = True
        result = self.app.test_cli_runner().invoke(args=['process-email-queue'])
        self.assertNotEqual(result.exit_code, 0)
        from app.models import EmailDelivery
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).status, 'pending')

    def test_cli_defaults_to_simulation_and_does_not_print_personal_content(self):
        result = self.app.test_cli_runner().invoke(args=['process-email-queue', '--limit', '1'])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn('"simulated": 1', result.output)
        self.assertNotIn('ana@example.com', result.output)
        self.assertNotIn('Ana Silva', result.output)

    def test_controlled_run_never_processes_other_dispatches(self):
        from app.models import EmailDelivery, EmailDispatch
        from app.email_dispatches.worker import run_worker
        from app.email_dispatches.transport import SimulationTransport
        with self.app.extensions['db_sessionmaker']() as db:
            db.add(EmailDispatch(id=2, batch_id=1, review_digest='another-review', template_name='Teste', client_name='Teste', event_title='Teste'))
            db.get(EmailDelivery, 2).dispatch_id = 2
            db.commit()
        transport = SimulationTransport()
        run_worker(self.app, transport=transport, dispatch_id=2, now=self.clock.now, sleep=self.clock.sleep)
        self.assertEqual([str(m['To']) for m in transport.messages], ['bia@example.com'])
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).status, 'pending')

    def test_retry_keeps_attempt_history_and_simulation_is_not_real_acceptance(self):
        from app.email_dispatches.transport import SimulationTransport
        from app.models import EmailDelivery, EmailAttempt, EmailAction
        self.run_queue(SimulationTransport(), limit=1)
        self.fx.client.post('/email-deliveries/1/retry', data={'csrf_token': self.fx.token, 'confirm': 'yes'})
        self.run_queue(SimulationTransport(), limit=1)
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailDelivery, 1).attempts, 2)
            self.assertEqual(db.get(EmailDelivery, 1).status, 'simulated')
            self.assertEqual(db.query(EmailAttempt).filter_by(delivery_id=1).count(), 2)
            self.assertEqual(db.query(EmailAction).filter_by(delivery_id=1).one().action, 'retry_simulated')

    def test_deleting_simulated_batch_also_removes_attempts_and_actions(self):
        from app.email_dispatches.transport import SimulationTransport
        from app.models import EmailAttempt, EmailAction
        self.run_queue(SimulationTransport())
        self.fx.client.post('/email-deliveries/1/retry', data={'csrf_token': self.fx.token, 'confirm': 'yes'})
        self.fx.client.post('/email-dispatches/1/cancel', data={'csrf_token': self.fx.token, 'confirm': 'yes'})
        response = self.fx.client.post('/batches/1/delete', data={'csrf_token': self.fx.token, 'confirm': 'yes'})
        self.assertEqual(response.status_code, 302)
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.query(EmailAttempt).count(), 0)
            self.assertEqual(db.query(EmailAction).count(), 0)

    def test_retry_requires_confirmation_and_uncertain_resolution(self):
        from app.models import EmailDelivery
        with self.app.extensions['db_sessionmaker']() as db:
            db.get(EmailDelivery, 1).status = 'uncertain'
            db.commit()
        url = '/email-deliveries/1/retry'
        self.assertEqual(self.fx.client.post(url, data={'csrf_token': self.fx.token, 'confirm': 'yes'}).status_code, 409)
        resolve = '/email-deliveries/1/resolve'
        self.assertEqual(self.fx.client.post(resolve, data={'csrf_token': self.fx.token, 'outcome': 'failed'}).status_code, 400)
        self.assertEqual(self.fx.client.post(resolve, data={'csrf_token': self.fx.token, 'confirm': 'yes', 'outcome': 'failed'}).status_code, 302)
        self.assertEqual(self.fx.client.post(url, data={'confirm': 'yes'}).status_code, 400)
        self.assertEqual(self.fx.client.post(url, data={'csrf_token': self.fx.token, 'confirm': 'yes'}).status_code, 302)
        self.assertEqual(self.fx.client.post(url, data={'csrf_token': self.fx.token, 'confirm': 'yes'}).status_code, 409)


class SmtpTransportTests(unittest.TestCase):
    def settings(self):
        return dict(EMAIL_SMTP_HOST='smtp.example.com', EMAIL_SMTP_PORT=587, EMAIL_SMTP_SECURITY='starttls',
                    EMAIL_SMTP_USERNAME='test-user', EMAIL_SMTP_PASSWORD='test-only', EMAIL_SMTP_TIMEOUT=10)

    def test_explicit_login_challenge_authenticates_before_sending(self):
        from email.message import EmailMessage
        from app.email_dispatches.transport import SmtpTransport
        message = EmailMessage()
        message['From'], message['To'] = 'sender@example.com', 'ana@example.com'
        message.set_content('Teste')
        class Server:
            esmtp_features = {'auth': 'LOGIN PLAIN'}
            authenticated = False
            def ehlo(self):
                pass
            def ehlo_or_helo_if_needed(self):
                pass
            def starttls(self, *, context):
                pass
            def login(self, *args):
                raise AssertionError('Automatic authentication should not be used')
            def auth_login(self, challenge=None):
                return 'test-only'
            def auth(self, mechanism, callback, *, initial_response_ok):
                if mechanism != 'LOGIN' or initial_response_ok or self.user != 'test-user' or self.password != 'test-only':
                    raise AssertionError('Incorrect challenge authentication')
                self.authenticated = True
                return 235, b'OK'
            def send_message(self, message, **kwargs):
                if not self.authenticated:
                    raise AssertionError('Message submitted before authentication')
                return {}
            def quit(self):
                pass
        config = self.settings()
        config['EMAIL_SMTP_AUTH_METHOD'] = 'login'
        with patch('app.email_dispatches.transport.smtplib.SMTP', return_value=Server()):
            SmtpTransport(config).send(message)

    def test_tls_connection_success_remains_success_if_quit_disconnects(self):
        from email.message import EmailMessage
        from app.email_dispatches.transport import SmtpTransport
        message = EmailMessage()
        message['From'], message['To'] = 'sender@example.com', 'ana@example.com'
        message.set_content('Certificado')
        class Server:
            encrypted = False
            def ehlo(self):
                return 250, b'OK'
            def starttls(self, *, context):
                self.encrypted = context.check_hostname
            def login(self, username, password):
                if not self.encrypted:
                    raise AssertionError('Authentication before TLS')
            def send_message(self, msg, from_addr, to_addrs):
                if str(msg['To']) != 'ana@example.com' or to_addrs != ['ana@example.com']:
                    raise AssertionError('Wrong envelope')
                return {}
            def quit(self):
                raise smtplib.SMTPServerDisconnected('after acceptance')
            def close(self):
                pass
        with patch('app.email_dispatches.transport.smtplib.SMTP', return_value=Server()):
            SmtpTransport(self.settings()).send(message)

    def test_disconnect_during_data_is_uncertain_but_definite_4xx_is_retryable(self):
        from email.message import EmailMessage
        from app.email_dispatches.transport import SendFailure, SmtpTransport
        message = EmailMessage()
        message['From'], message['To'] = 'sender@example.com', 'ana@example.com'
        message.set_content('Certificado')
        for error, outcome in [(smtplib.SMTPServerDisconnected('lost'), 'uncertain'),
                               (smtplib.SMTPDataError(451, b'try later'), 'temporary'),
                               (smtplib.SMTPRecipientsRefused({'ana@example.com': (550, b'unknown')}), 'permanent')]:
            with self.subTest(outcome=outcome):
                server = unittest.mock.MagicMock()
                server.send_message.side_effect = error
                with patch('app.email_dispatches.transport.smtplib.SMTP', return_value=server):
                    with self.assertRaises(SendFailure) as caught:
                        SmtpTransport(self.settings()).send(message)
                    self.assertEqual(caught.exception.outcome, outcome)
