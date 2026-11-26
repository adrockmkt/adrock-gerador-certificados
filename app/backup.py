"""Offline backup/isolated restore verification; stdlib only, no app secrets."""
import argparse
import fcntl
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote


def check_database(path):
    try:
        with sqlite3.connect('file:' + quote(str(path)) + '?mode=ro', uri=True) as db:
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('Falha na integridade do banco restaurado.')
    except sqlite3.Error:
        raise ValueError('Banco ausente ou inválido no backup.') from None


def check_private_files(database, private):
    private = private.resolve()
    with sqlite3.connect('file:' + quote(str(database)) + '?mode=ro', uri=True) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        queries = [('certificates', "SELECT file_key FROM certificates WHERE status='completed'"),
                   ('pdf_templates', 'SELECT file_key FROM pdf_templates'),
                   ('generation_batches', 'SELECT zip_file_key FROM generation_batches WHERE zip_file_key IS NOT NULL'),
                   ('csv_imports', "SELECT file_key FROM csv_imports WHERE status='pending'")]
        for table, query in queries:
            if table not in tables:
                continue
            for (key,) in db.execute(query):
                if not key:
                    raise ValueError('Referência de arquivo ausente no backup.')
                path = (private / key).resolve()
                if not path.is_relative_to(private) or not path.is_file():
                    raise ValueError('Arquivo privado ausente ou inválido no backup.')
                if path.suffix == '.zip':
                    with zipfile.ZipFile(path) as archive:
                        if archive.testzip() is not None:
                            raise ValueError('ZIP inválido no backup.')
                elif path.suffix == '.pdf':
                    with path.open('rb') as source:
                        if source.read(5) != b'%PDF-':
                            raise ValueError('PDF inválido no backup.')


def archive_data(data_dir, archive_dir):
    """Caller must stop web app and timers first. File lock excludes workers."""
    data, destination = Path(data_dir).resolve(), Path(archive_dir).resolve()
    database = data / 'certificates.sqlite3'
    if not database.is_file() or destination.is_relative_to(data):
        raise ValueError('Banco ausente ou destino dentro dos dados da aplicação.')
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = database.with_suffix('.email-worker.lock')
    with lock_path.open('a+b') as lock:
        owner = database.stat()
        if os.geteuid() == 0:
            os.fchown(lock.fileno(), owner.st_uid, owner.st_gid)
        os.fchmod(lock.fileno(), 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Worker ativo. Pare os serviços antes do backup.') from None
        check_database(database)
        paths = [data] + list(data.rglob('*'))
        if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in paths):
            raise ValueError('Backup recusado: links ou arquivos especiais nos dados.')
        descriptor, temporary = tempfile.mkstemp(prefix='.backup-', dir=destination)
        os.close(descriptor)
        try:
            with tarfile.open(temporary, 'w:gz') as archive:
                archive.add(data, arcname='gerador-certificados', recursive=True)
            with open(temporary, 'rb') as file:
                os.fsync(file.fileno())
            name = 'backup-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8] + '.tar.gz'
            target = destination / name
            os.replace(temporary, target)
            target.chmod(0o600)
            return target
        finally:
            Path(temporary).unlink(missing_ok=True)


def verify_backup(archive_path, target_dir):
    target = Path(target_dir).absolute()
    if target.exists() or target.is_symlink():
        raise ValueError('O destino de restauração deve ser novo e isolado.')
    target.mkdir(parents=True, mode=0o700)
    try:
        with tarfile.open(archive_path, 'r:gz') as archive:
            total = 0
            seen = set()
            for entry in archive:
                path = PurePosixPath(entry.name)
                if (path.is_absolute() or '..' in path.parts or not path.parts
                        or path.parts[0] != 'gerador-certificados' or entry.name in seen
                        or not (entry.isdir() or entry.isfile())):
                    raise ValueError('Arquivo inseguro no backup.')
                seen.add(entry.name)
                total += entry.size
                if total > 10 * 1024 ** 3:
                    raise ValueError('Backup excede o limite de restauração de 10 GiB.')
                destination = target.joinpath(*path.parts)
                if entry.isdir():
                    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(descriptor, 'wb') as out, archive.extractfile(entry) as source:
                        shutil.copyfileobj(source, out)
        database = target / 'gerador-certificados/certificates.sqlite3'
        check_database(database)
        check_private_files(database, target / 'gerador-certificados/private')
        return {'integrity': 'ok', 'files': len(seen)}
    except (OSError, tarfile.TarError, sqlite3.Error, zipfile.BadZipFile, ValueError) as exc:
        shutil.rmtree(target)
        raise ValueError('Falha na verificação/restauração isolada do backup.') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    backup = commands.add_parser('archive')
    backup.add_argument('--data-dir', required=True)
    backup.add_argument('--archive-dir', required=True)
    verify = commands.add_parser('verify')
    verify.add_argument('archive')
    verify.add_argument('--target', required=True)
    args = parser.parse_args()
    try:
        result = str(archive_data(args.data_dir, args.archive_dir)) if args.command == 'archive' else verify_backup(args.archive, args.target)
        print(json.dumps(result))
    except ValueError:
        parser.exit(1, 'Falha no backup ou na restauração. Verifique diretórios e serviços; nenhum segredo foi exibido.\n')


if __name__ == '__main__':
    main()
