import hashlib
import json
from pathlib import Path

from sqlalchemy import delete, select

from app.certificates.names import certificate_filename
from app.email_templates.content import render_email
from app.imports.parser import clean_email
from app.models import Certificate, EmailAction, EmailAttempt, EmailDelivery, EmailDispatch, Participant

ACTIVE = ('pending', 'processing', 'uncertain')


def lock_writes(db):
    # Queue creation, cancellation and deletion must serialize on SQLite.
    # Call before any writes, including flush, in the request transaction.
    if db.bind.dialect.name != 'sqlite':
        raise ValueError('A fila está disponível apenas para SQLite nesta versão.')
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')


def pdf_fingerprint(storage, batch_id, key):
    if not key:
        raise ValueError('PDF não encontrado.')
    root = Path(storage).resolve()
    expected = root / 'generated' / str(batch_id)
    path = (root / key).resolve()
    if (not path.is_relative_to(root) or path.parent != expected
            or path.suffix != '.pdf' or not path.is_file()):
        raise ValueError('PDF indisponível ou fora do diretório do lote.')
    digest = hashlib.sha256()
    try:
        with path.open('rb') as source:
            for block in iter(lambda: source.read(65536), b''):
                digest.update(block)
    except OSError as exc:
        raise ValueError('Não foi possível ler o certificado.') from exc
    return digest.hexdigest()


def prepare_messages(db, storage, batch, event, client, template, ids):
    if batch.status not in ('completed', 'completed_with_errors'):
        raise ValueError('Conclua a geração antes de preparar o envio.')
    if template.client_id != client.id:
        raise ValueError('Escolha um modelo deste cliente.')
    if not ids or len(ids) > 500 or len(ids) != len(set(ids)):
        raise ValueError('Selecione de 1 a 500 certificados diferentes.')
    if db.scalar(select(EmailDelivery.id).where(EmailDelivery.certificate_id.in_(ids)).limit(1)):
        raise ValueError('Há certificados já incluídos em uma fila. Consulte o histórico.')
    rows = db.execute(select(Certificate, Participant).join(Participant, Certificate.participant_id == Participant.id)
                      .where(Certificate.batch_id == batch.id, Certificate.id.in_(ids)).order_by(Certificate.id)).all()
    if len(rows) != len(ids):
        raise ValueError('Há certificados que não pertencem a este lote.')
    messages = []
    for cert, person in rows:
        if cert.status != 'completed' or person.event_id != event.id:
            raise ValueError('Participante ou certificado incompatível com este evento.')
        recipient = clean_email(person.email or '')
        if not recipient:
            raise ValueError('Há participantes sem e-mail. Ajuste a seleção.')
        subject, html = render_email(template.subject, template.html, {
            'nome': person.first_name, 'sobrenome': person.last_name,
            'nome_completo': f'{person.first_name} {person.last_name}',
            'evento': event.title, 'cliente': client.name})
        messages.append(dict(certificate_id=cert.id, recipient_name=f'{person.first_name} {person.last_name}',
                             recipient=recipient, subject=subject, html=html, file_key=cert.file_key,
                             filename=certificate_filename(event.title, person.first_name, person.last_name, person.id),
                             pdf_sha256=pdf_fingerprint(storage, batch.id, cert.file_key)))
    return messages


def review_fingerprint(messages, template_name):
    return hashlib.sha256(json.dumps([template_name, messages], sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def duplicate_count(messages):
    recipients = [m['recipient'].casefold() for m in messages]
    return len(recipients) - len(set(recipients))


def discard_for_batches(db, batch_ids):
    lock_writes(db)
    dispatch_ids = select(EmailDispatch.id).where(EmailDispatch.batch_id.in_(batch_ids))
    if db.scalar(select(EmailDelivery.id).where(EmailDelivery.dispatch_id.in_(dispatch_ids), EmailDelivery.status.in_(ACTIVE)).limit(1)):
        raise ValueError('Há envios pendentes ou incertos. Cancele os pendentes e revise o histórico antes de excluir.')
    delivery_ids = select(EmailDelivery.id).where(EmailDelivery.dispatch_id.in_(dispatch_ids))
    db.execute(delete(EmailAttempt).where(EmailAttempt.delivery_id.in_(delivery_ids)))
    db.execute(delete(EmailAction).where(EmailAction.delivery_id.in_(delivery_ids)))
    db.execute(delete(EmailDelivery).where(EmailDelivery.dispatch_id.in_(dispatch_ids)))
    db.execute(delete(EmailDispatch).where(EmailDispatch.batch_id.in_(batch_ids)))


def discard_for_certificate(db, certificate_id):
    lock_writes(db)
    if db.scalar(select(EmailDelivery.id).where(EmailDelivery.certificate_id == certificate_id,
                                             EmailDelivery.status.in_(ACTIVE)).limit(1)):
        raise ValueError('Este certificado possui envio pendente ou incerto. Revise o histórico antes de excluir.')
    delivery_ids = select(EmailDelivery.id).where(EmailDelivery.certificate_id == certificate_id)
    db.execute(delete(EmailAttempt).where(EmailAttempt.delivery_id.in_(delivery_ids)))
    db.execute(delete(EmailAction).where(EmailAction.delivery_id.in_(delivery_ids)))
    db.execute(delete(EmailDelivery).where(EmailDelivery.certificate_id == certificate_id))
