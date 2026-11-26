import fcntl
import hashlib
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate
from html.parser import HTMLParser
from pathlib import Path

from sqlalchemy import select, update

from app.email_dispatches.service import lock_writes
from app.email_dispatches.transport import SendFailure, SimulationTransport, SmtpTransport
from app.imports.parser import clean_email
from app.models import EmailAttempt, EmailDelivery, EmailDispatch, EmailWorkerState


@contextmanager
def worker_lock(app):
    engine = app.extensions['db_engine']
    if engine.dialect.name != 'sqlite' or not engine.url.database or engine.url.database == ':memory:':
        raise ValueError('O worker exige banco SQLite em arquivo local.')
    path = Path(engine.url.database).resolve().with_suffix('.email-worker.lock')
    # Never unlink: unlinking a lock held by another process would break exclusion.
    with path.open('a+b') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Outro worker já está processando este banco.') from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class TextContent(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def build_message(app, delivery, batch_id):
    root = Path(app.config['PRIVATE_STORAGE_DIR']).resolve()
    path = (root / delivery.file_key).resolve()
    if path.parent != root / 'generated' / str(batch_id) or path.suffix != '.pdf' or not path.is_relative_to(root):
        raise ValueError('invalid_attachment')
    with path.open('rb') as source:
        pdf = source.read(15 * 1024 * 1024 + 1)
    if (len(pdf) > 15 * 1024 * 1024 or not pdf.startswith(b'%PDF-')
            or hashlib.sha256(pdf).hexdigest() != delivery.pdf_sha256):
        raise ValueError('attachment_changed')
    if not clean_email(delivery.recipient) or not clean_email(delivery.sender):
        raise ValueError('invalid_address')
    text = TextContent()
    text.feed(delivery.html)
    message = EmailMessage(policy=SMTP)
    message['From'], message['To'] = delivery.sender, delivery.recipient
    message['Subject'] = delivery.subject
    message['Date'] = formatdate(localtime=False)
    message['Message-ID'] = delivery.message_id
    if delivery.reply_to:
        message['Reply-To'] = clean_email(delivery.reply_to)
    message.set_content('\n'.join(text.parts), cte='quoted-printable')
    message.add_alternative(delivery.html, subtype='html', cte='quoted-printable')
    message.add_attachment(pdf, maintype='application', subtype='pdf', filename=delivery.filename)
    return message


def recover_abandoned(app, now):
    with app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        rows = db.scalars(select(EmailDelivery).where(EmailDelivery.status == 'processing')).all()
        for delivery in rows:
            delivery.status, delivery.last_error = 'uncertain', 'worker_interrupted'
        db.execute(update(EmailAttempt).where(EmailAttempt.status == 'processing').values(
            status='uncertain', error_code='worker_interrupted', finished_at=now))
        db.commit()
        return len(rows)


def reserve(app, now, interval, sender, reply_to, transport, dispatch_id=None):
    with app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        query = select(EmailDelivery).where(EmailDelivery.status == 'pending', EmailDelivery.next_attempt_at <= now)
        if dispatch_id is not None:
            query = query.where(EmailDelivery.dispatch_id == dispatch_id)
        delivery = db.scalar(query.order_by(EmailDelivery.id).limit(1))
        if delivery is None:
            return None, 0
        pacing = db.get(EmailWorkerState, 1)
        if pacing is None:
            pacing = EmailWorkerState(id=1, next_at=0)
            db.add(pacing)
        if pacing.next_at > now:
            return None, min(pacing.next_at - now, 60)
        pacing.next_at = now + interval
        delivery.status = 'processing'
        delivery.attempts += 1
        delivery.cycle_attempts += 1
        delivery.sender = delivery.sender or sender
        delivery.reply_to = delivery.reply_to if delivery.message_id else reply_to
        delivery.message_id = delivery.message_id or f'<{uuid.uuid4().hex}@{sender.rsplit("@", 1)[1]}>'
        attempt = EmailAttempt(delivery_id=delivery.id, number=delivery.attempts, transport=transport,
                               status='processing', sender=delivery.sender, reply_to=delivery.reply_to,
                               message_id=delivery.message_id, started_at=now)
        db.add(attempt)
        batch_id = db.get(EmailDispatch, delivery.dispatch_id).batch_id
        db.commit()
        return (delivery, attempt.id, batch_id), 0


def finish(app, delivery_id, attempt_id, outcome, code, now):
    with app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        delivery = db.get(EmailDelivery, delivery_id)
        attempt = db.get(EmailAttempt, attempt_id)
        if delivery.status != 'processing' or attempt.status != 'processing':
            raise ValueError('O estado da tentativa mudou durante o processamento.')
        attempt.status, attempt.error_code, attempt.finished_at = outcome, code, now
        delivery.last_error = code
        if outcome == 'temporary':
            delivery.status = 'pending' if delivery.cycle_attempts < 3 else 'failed'
            delivery.next_attempt_at = now + 60 * (2 ** (delivery.cycle_attempts - 1))
        else:
            delivery.status = 'failed' if outcome == 'permanent' else outcome
        db.commit()
        return delivery.status


def run_worker(app, *, transport=None, limit=500, allow_real=False, dispatch_id=None, now=time.time, sleep=time.sleep):
    if not 1 <= limit <= 500:
        raise ValueError('O limite deve estar entre 1 e 500 mensagens por execução.')
    rate = int(app.config.get('EMAIL_RATE_PER_MINUTE', 30))
    if not 1 <= rate <= 120:
        raise ValueError('Configure de 1 a 120 mensagens por minuto, respeitando a cota do provedor.')
    name = transport.name if transport is not None else app.config.get('EMAIL_TRANSPORT', 'simulated')
    if name not in ('smtp', 'simulated'):
        raise ValueError('Transporte de e-mail inválido.')
    if name == 'smtp' and (not allow_real or not app.config.get('EMAIL_SEND_ENABLED')):
        raise ValueError('Envio real bloqueado. Exige EMAIL_SEND_ENABLED=1 e --allow-real, após homologação.')
    sender = clean_email(app.config.get('EMAIL_FROM', '') or ('certificates@example.invalid' if name == 'simulated' else ''))
    reply_to = clean_email(app.config.get('EMAIL_REPLY_TO', ''))
    if not sender:
        raise ValueError('Configure EMAIL_FROM antes de enviar.')
    if transport is None:
        transport = SmtpTransport(app.config) if name == 'smtp' else SimulationTransport(capture=False)
    results = Counter()
    with worker_lock(app):
        results['recovered_uncertain'] = recover_abandoned(app, now())
        processed = 0
        while processed < limit:
            reserved, wait = reserve(app, now(), 60 / rate, sender, reply_to, name, dispatch_id)
            if wait:
                sleep(wait)
                continue
            if reserved is None:
                break
            delivery, attempt_id, batch_id = reserved
            outcome, code = 'simulated' if name == 'simulated' else 'accepted', None
            try:
                message = build_message(app, delivery, batch_id)
            except (OSError, ValueError):
                outcome, code = 'permanent', 'invalid_attachment_or_message'
            else:
                try:
                    transport.send(message)
                except SendFailure as exc:
                    outcome, code = exc.outcome, exc.code
                except Exception:
                    outcome, code = 'uncertain', 'unexpected_transport_error'
            status = finish(app, delivery.id, attempt_id, outcome, code, now())
            results[status] += 1
            processed += 1
            if code in ('authentication_failed', 'tls_or_protocol_error'):
                break
    return dict(results)
