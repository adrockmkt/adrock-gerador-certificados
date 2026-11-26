from collections import Counter, defaultdict
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select, update

from app.auth.routes import login_required, require_csrf
from app.email_dispatches.service import duplicate_count, lock_writes, pdf_fingerprint, prepare_messages, review_fingerprint
from app.imports.parser import clean_email
from app.email_templates.content import preview_document
from app.models import Certificate, Client, EmailAction, EmailAttempt, EmailDelivery, EmailDispatch, EmailTemplate, Event, GenerationBatch, Participant

email_dispatches_bp = Blueprint('email_dispatches', __name__)
LABELS = {'pending': 'Pendente', 'cancelled': 'Cancelado', 'processing': 'Em processamento',
          'accepted': 'Aceito pelo serviço', 'failed': 'Falha', 'uncertain': 'Resultado incerto',
          'simulated': 'Simulado (não enviado)', 'temporary': 'Recusa temporária', 'permanent': 'Falha definitiva'}
ERRORS = {'invalid_attachment_or_message': 'PDF alterado/indisponível ou mensagem inválida. Confira antes de tentar novamente.',
          'temporary_refusal': 'Recusa temporária do serviço.', 'recipient_refused': 'O serviço recusou o destinatário.',
          'smtp_refused': 'O serviço recusou a mensagem.', 'authentication_failed': 'Falha de autenticação no serviço. Revise a configuração.',
          'tls_or_protocol_error': 'Falha na conexão segura. Revise a configuração.',
          'connection_failed': 'Não foi possível conectar ao serviço.', 'connection_lost': 'A conexão caiu durante o envio. Consulte o provedor.',
          'worker_interrupted': 'O processamento foi interrompido. Consulte o provedor antes de reenviar.',
          'unexpected_transport_error': 'O resultado não pôde ser confirmado. Consulte o provedor.'}
ACTION_LABELS = {'retry_failed': 'Nova tentativa autorizada após falha', 'retry_cancelled': 'Retomada autorizada após cancelamento',
                 'retry_simulated': 'Retomada autorizada após simulação', 'resolve_failed': 'Operador confirmou não aceitação no provedor',
                 'resolve_accepted': 'Operador confirmou aceitação no provedor', 'cancel_pending': 'Cancelamento de pendente autorizado'}


@email_dispatches_bp.app_template_filter('email_time')
def email_time(timestamp):
    return datetime.fromtimestamp(timestamp, ZoneInfo('America/Sao_Paulo')).strftime('%d/%m/%Y %H:%M:%S')


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='certificate-email-review-v1')


def context(db, batch_id):
    batch = db.get(GenerationBatch, batch_id)
    if batch is None:
        abort(404)
    event = db.get(Event, batch.event_id)
    client = db.get(Client, event.client_id)
    return batch, event, client


@email_dispatches_bp.get('/batches/<int:batch_id>/email')
@login_required
def prepare(batch_id):
    with current_app.extensions['db_sessionmaker']() as db:
        batch, event, client = context(db, batch_id)
        dispatches = db.scalars(select(EmailDispatch).where(EmailDispatch.batch_id == batch_id).order_by(EmailDispatch.id)).all()
        queued = set(db.scalars(select(EmailDelivery.certificate_id).where(
            EmailDelivery.dispatch_id.in_([d.id for d in dispatches]))).all())
        templates = db.scalars(select(EmailTemplate).where(EmailTemplate.client_id == client.id)).all()
        rows = db.execute(select(Certificate, Participant).join(Participant, Certificate.participant_id == Participant.id)
                          .where(Certificate.batch_id == batch_id).order_by(Certificate.id)).all()
        choices = []
        for certificate, person in rows:
            reason = ''
            try:
                if certificate.id in queued:
                    raise ValueError('Já incluído em uma fila. Consulte o histórico.')
                if batch.status not in ('completed', 'completed_with_errors') or certificate.status != 'completed' or person.event_id != event.id:
                    raise ValueError('Certificado não disponível para este evento.')
                if not clean_email(person.email or ''):
                    raise ValueError('Sem e-mail')
                pdf_fingerprint(current_app.config['PRIVATE_STORAGE_DIR'], batch_id, certificate.file_key)
            except ValueError as exc:
                reason = str(exc)
            choices.append((certificate, person, reason))
    return render_template('email_dispatches/prepare.html', batch=batch, event=event, client=client,
                           templates=templates, choices=choices, dispatches=dispatches)


@email_dispatches_bp.post('/batches/<int:batch_id>/email/review')
@login_required
def review(batch_id):
    require_csrf()
    with current_app.extensions['db_sessionmaker']() as db:
        batch, event, client = context(db, batch_id)
        try:
            template_id = int(request.form.get('template_id', ''))
            ids = [int(value) for value in request.form.getlist('certificate_ids')]
            template = db.get(EmailTemplate, template_id)
            if template is None:
                raise ValueError('Selecione um modelo válido.')
            messages = prepare_messages(db, current_app.config['PRIVATE_STORAGE_DIR'], batch, event, client, template, ids)
        except (ValueError, TypeError) as exc:
            abort(400, description=str(exc))
        token = signer().dumps({'batch': batch.id, 'template': template.id, 'ids': ids,
                                'digest': review_fingerprint(messages, template.name)})
    return render_template('email_dispatches/review.html', batch=batch, event=event, client=client,
                           messages=messages, template=template, review_token=token, duplicates=duplicate_count(messages),
                           document=preview_document(messages[0]['html']))


@email_dispatches_bp.post('/batches/<int:batch_id>/email/confirm')
@login_required
def confirm(batch_id):
    require_csrf()
    if request.form.get('confirmed') != 'yes':
        abort(400, description='Confirme a conferência dos destinatários e anexos.')
    try:
        reviewed = signer().loads(request.form.get('review_token', ''), max_age=1800)
        if reviewed['batch'] != batch_id:
            raise ValueError('Lote incompatível.')
    except (BadSignature, SignatureExpired, ValueError, KeyError, TypeError):
        abort(400, description='Revisão inválida ou expirada. Confira o lote novamente.')
    with current_app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        batch, event, client = context(db, batch_id)
        existing = db.scalar(select(EmailDispatch).where(EmailDispatch.batch_id == batch_id,
                                                       EmailDispatch.review_digest == reviewed['digest']))
        if existing:
            return redirect(url_for('email_dispatches.detail', dispatch_id=existing.id))
        template = db.get(EmailTemplate, reviewed['template'])
        if template is None:
            abort(409, description='O modelo mudou. Confira o lote novamente.')
        try:
            messages = prepare_messages(db, current_app.config['PRIVATE_STORAGE_DIR'], batch, event, client, template, reviewed['ids'])
        except ValueError as exc:
            abort(409, description=str(exc))
        if review_fingerprint(messages, template.name) != reviewed['digest']:
            abort(409, description='Os dados, o modelo ou os PDFs mudaram. Confira o lote novamente.')
        if duplicate_count(messages) and request.form.get('confirm_duplicates') != 'yes':
            abort(400, description='Confirme que revisou os e-mails repetidos.')
        dispatch = EmailDispatch(batch_id=batch.id, review_digest=reviewed['digest'], template_name=template.name,
                                 client_name=client.name, event_title=event.title)
        db.add(dispatch)
        db.flush()
        for message in messages:
            db.add(EmailDelivery(dispatch_id=dispatch.id, **message))
        db.commit()
        dispatch_id = dispatch.id
    return redirect(url_for('email_dispatches.detail', dispatch_id=dispatch_id))


@email_dispatches_bp.get('/email-dispatches/<int:dispatch_id>')
@login_required
def detail(dispatch_id):
    with current_app.extensions['db_sessionmaker']() as db:
        dispatch = db.get(EmailDispatch, dispatch_id)
        if dispatch is None:
            abort(404)
        deliveries = db.scalars(select(EmailDelivery).where(EmailDelivery.dispatch_id == dispatch_id).order_by(EmailDelivery.id)).all()
        attempts = defaultdict(list)
        actions = defaultdict(list)
        ids = [d.id for d in deliveries]
        for attempt in db.scalars(select(EmailAttempt).where(EmailAttempt.delivery_id.in_(ids)).order_by(EmailAttempt.id)):
            attempts[attempt.delivery_id].append(attempt)
        for action in db.scalars(select(EmailAction).where(EmailAction.delivery_id.in_(ids)).order_by(EmailAction.id)):
            actions[action.delivery_id].append(action)
    return render_template('email_dispatches/detail.html', dispatch=dispatch, deliveries=deliveries,
                           labels=LABELS, counts=Counter(d.status for d in deliveries), attempts=attempts, actions=actions,
                           errors=ERRORS, action_labels=ACTION_LABELS,
                           simulated=current_app.config.get('EMAIL_TRANSPORT', 'simulated') == 'simulated')


@email_dispatches_bp.post('/email-dispatches/<int:dispatch_id>/cancel')
@login_required
def cancel(dispatch_id):
    require_csrf()
    if request.form.get('confirm') != 'yes':
        abort(400, description='Confirme o cancelamento dos envios pendentes.')
    with current_app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        if db.get(EmailDispatch, dispatch_id) is None:
            abort(404)
        pending_ids = db.scalars(select(EmailDelivery.id).where(EmailDelivery.dispatch_id == dispatch_id, EmailDelivery.status == 'pending')).all()
        for delivery_id in pending_ids:
            db.add(EmailAction(delivery_id=delivery_id, actor_id=session['admin_id'], action='cancel_pending', created_at=time.time()))
        db.execute(update(EmailDelivery).where(EmailDelivery.dispatch_id == dispatch_id, EmailDelivery.status == 'pending').values(status='cancelled'))
        db.commit()
    return redirect(url_for('email_dispatches.detail', dispatch_id=dispatch_id))


@email_dispatches_bp.post('/email-deliveries/<int:delivery_id>/retry')
@login_required
def retry(delivery_id):
    require_csrf()
    if request.form.get('confirm') != 'yes':
        abort(400, description='Confirme a nova tentativa.')
    with current_app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        delivery = db.get(EmailDelivery, delivery_id)
        if delivery is None:
            abort(404)
        if delivery.status not in ('failed', 'cancelled', 'simulated'):
            abort(409, description='Só é possível retomar falhas, cancelados ou simulações. Resolva resultados incertos antes.')
        db.add(EmailAction(delivery_id=delivery.id, actor_id=session['admin_id'], action='retry_' + delivery.status, created_at=time.time()))
        delivery.status, delivery.cycle_attempts, delivery.next_attempt_at = 'pending', 0, 0
        delivery.sender = delivery.reply_to = delivery.message_id = delivery.last_error = None
        db.commit()
        dispatch_id = delivery.dispatch_id
    return redirect(url_for('email_dispatches.detail', dispatch_id=dispatch_id))


@email_dispatches_bp.post('/email-deliveries/<int:delivery_id>/resolve')
@login_required
def resolve(delivery_id):
    require_csrf()
    outcome = request.form.get('outcome')
    if request.form.get('confirm') != 'yes' or outcome not in ('accepted', 'failed'):
        abort(400, description='Confira o resultado no provedor e confirme a resolução.')
    with current_app.extensions['db_sessionmaker']() as db:
        lock_writes(db)
        delivery = db.get(EmailDelivery, delivery_id)
        if delivery is None:
            abort(404)
        if delivery.status != 'uncertain':
            abort(409, description='Esta mensagem não está com resultado incerto.')
        delivery.status = outcome
        delivery.last_error = None
        db.add(EmailAction(delivery_id=delivery.id, actor_id=session['admin_id'], action='resolve_' + outcome, created_at=time.time()))
        db.commit()
        dispatch_id = delivery.dispatch_id
    return redirect(url_for('email_dispatches.detail', dispatch_id=dispatch_id))
