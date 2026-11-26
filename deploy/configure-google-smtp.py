"""Run locally: hidden password input, encrypted SSH stdin, never Git/chat/argv."""
import argparse
import getpass
import json
import re
import subprocess

remote = '''
import json,os,sys,tempfile
from pathlib import Path
data=json.load(sys.stdin)
path=Path('/etc/adrock/gerador-certificados.env')
settings={'EMAIL_TRANSPORT':'simulated','EMAIL_SEND_ENABLED':'0',
 'EMAIL_FROM':data['account'],'EMAIL_REPLY_TO':data['account'],
 'EMAIL_SMTP_HOST':'smtp.gmail.com','EMAIL_SMTP_PORT':'587',
 'EMAIL_SMTP_SECURITY':'starttls','EMAIL_SMTP_AUTH_METHOD':'login','EMAIL_SMTP_USERNAME':data['account'],
 'EMAIL_SMTP_PASSWORD':data['password'],'EMAIL_SMTP_TIMEOUT':'30','EMAIL_RATE_PER_MINUTE':'30'}
lines=[line for line in path.read_text().splitlines() if line.split('=',1)[0] not in settings]
lines += [key+'='+value for key,value in settings.items()]
fd,tmp=tempfile.mkstemp(prefix='.certgen-env-',dir=path.parent)
with os.fdopen(fd,'w') as out:
 out.write(chr(10).join(lines)+chr(10)); out.flush(); os.fsync(out.fileno())
os.chmod(tmp,0o600); os.replace(tmp,path)
print('SMTP Google configurado. Envio real permanece desabilitado.')
'''
# The static code has no secrets. Password travels only through SSH stdin.
def configure(account, password):
    import shlex
    password = password.replace(' ', '')
    if not re.fullmatch(r'[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', account) or not re.fullmatch(r'[A-Za-z0-9]{16}', password):
        raise ValueError('Use o endereço principal e a senha de aplicativo de 16 caracteres.')
    result = subprocess.run(['ssh', '-o', 'BatchMode=yes', 'adrock-bot',
                             'python3 -c ' + shlex.quote(remote)],
                            input=json.dumps({'account': account, 'password': password}), text=True,
                            capture_output=True)
    if result.returncode:
        raise ValueError('Falha ao configurar. Verifique o acesso SSH; nenhum segredo foi exibido.')
    return result.stdout.strip()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', required=True)
    args = parser.parse_args()
    try:
        print(configure(args.account, getpass.getpass('Senha de aplicativo Google (entrada oculta): ')))
    except ValueError as exc:
        parser.exit(1, str(exc) + '\n')
