import hashlib
import re
import secrets
from hmac import compare_digest

ROLES = {'admin': 'Администратор', 'analyst': 'Аналитик', 'viewer': 'Наблюдатель'}
DETAIL_ROLES = ('admin', 'analyst')
SESSION_SECONDS = 8 * 60 * 60
LOCK_SECONDS = 60
MAX_ATTEMPTS = 5


def identifier(value):
    value = value.strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{1,39}', value):
        raise ValueError('Укажите 2–40 латинских букв, цифр, точек, дефисов или знаков подчёркивания. '
                         'Начните с буквы или цифры.')
    return value


def password_digest(value, salt):
    return hashlib.scrypt(value.encode('utf-8'), salt=salt, n=2**15, r=8, p=3,
                          maxmem=64 * 1024**2, dklen=32)


def new_password(value):
    if len(value) < 12 or len(value.encode('utf-8')) > 256:
        raise ValueError('Пароль должен содержать не менее 12 символов и занимать до 256 байт.')
    salt = secrets.token_bytes(16)
    return salt, password_digest(value, salt)


def check_password(value, salt, digest):
    return len(value.encode('utf-8')) <= 256 and compare_digest(password_digest(value, salt), digest)


def session_digest(token):
    return hashlib.sha256(token.encode('ascii')).digest()
