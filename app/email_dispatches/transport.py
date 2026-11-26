"""SMTP TLS adapter. Never log provider replies (they may contain personal data)."""
import smtplib
import ssl


class SendFailure(Exception):
    def __init__(self, outcome, code):
        self.outcome, self.code = outcome, code
        super().__init__(code)


class SimulationTransport:
    name = 'simulated'

    def __init__(self, capture=True):
        self.messages = []
        self.capture = capture

    def send(self, message):
        # No socket, file export or log with personal content.
        if self.capture:
            self.messages.append(message)


class SmtpTransport:
    name = 'smtp'

    def __init__(self, config):
        self.host = config.get('EMAIL_SMTP_HOST', '').strip()
        self.port = int(config.get('EMAIL_SMTP_PORT', 587))
        self.security = config.get('EMAIL_SMTP_SECURITY', 'starttls')
        self.username = config.get('EMAIL_SMTP_USERNAME', '')
        self.password = config.get('EMAIL_SMTP_PASSWORD', '')
        self.timeout = int(config.get('EMAIL_SMTP_TIMEOUT', 30))
        self.auth_method = config.get('EMAIL_SMTP_AUTH_METHOD', 'auto')
        if (not self.host or not 1 <= self.port <= 65535 or self.security not in ('starttls', 'tls')
                or self.auth_method not in ('auto', 'login')
                or not self.username or not self.password or not 5 <= self.timeout <= 60):
            raise ValueError('Configure host, porta, autenticação e TLS do SMTP; timeout entre 5 e 60 segundos.')

    def send(self, message):
        server = None
        sending = False
        try:
            context = ssl.create_default_context()
            if self.security == 'tls':
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=context)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
            if self.auth_method == 'login':
                server.ehlo_or_helo_if_needed()
                if 'LOGIN' not in server.esmtp_features.get('auth', '').upper().split():
                    raise smtplib.SMTPNotSupportedError('LOGIN not advertised')
                server.user, server.password = self.username, self.password
                server.auth('LOGIN', server.auth_login, initial_response_ok=False)
            else:
                server.login(self.username, self.password)
            sending = True
            refused = server.send_message(message, from_addr=str(message['From']), to_addrs=[str(message['To'])])
            if refused:
                codes = [item[0] for item in refused.values()]
                raise SendFailure('temporary' if all(400 <= c < 500 for c in codes) else 'permanent', 'recipient_refused')
        except SendFailure:
            raise
        except smtplib.SMTPRecipientsRefused as exc:
            codes = [item[0] for item in exc.recipients.values()]
            raise SendFailure('temporary' if codes and all(400 <= c < 500 for c in codes) else 'permanent', 'recipient_refused') from None
        except smtplib.SMTPAuthenticationError:
            raise SendFailure('permanent', 'authentication_failed') from None
        except (smtplib.SMTPDataError, smtplib.SMTPSenderRefused, smtplib.SMTPHeloError) as exc:
            raise SendFailure('temporary' if 400 <= exc.smtp_code < 500 else 'permanent', 'smtp_refused') from None
        except (ssl.SSLError, smtplib.SMTPNotSupportedError):
            raise SendFailure('uncertain' if sending else 'permanent', 'tls_or_protocol_error') from None
        except (OSError, smtplib.SMTPException):
            raise SendFailure('uncertain' if sending else 'temporary', 'connection_lost' if sending else 'connection_failed') from None
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    try:
                        server.close()
                    except Exception:
                        pass
