import random
import string
import secrets
import uuid
import json
import urllib.parse


def random_email(length=random.randint(12, 14)):
    first_char = random.choice(string.ascii_lowercase)

    other_chars = []
    for _ in range(length - 1):
        if random.random() < 0.07:
            other_chars.append(random.choice(string.digits))
        else:
            other_chars.append(random.choice(string.ascii_lowercase))

    return first_char + ''.join(other_chars)


def generate_strong_password(length=random.randint(11, 15)):
    chars = string.ascii_letters + string.digits + "!@#$%^&*"

    while True:
        password = ''.join(secrets.choice(chars) for _ in range(length))

        if (any(c.islower() for c in password)
                and any(c.isupper() for c in password)
                and any(c.isdigit() for c in password)
                and any(c in "!@#$%^&*" for c in password)):
            return password


def generate_cursor_auth_url(
    base_url='https://authenticator.cursor.sh/',
    client_id='client_01GS6W3C96KW4WRS6Z93JCE2RJ',
    redirect_uri='https://cursor.com/api/auth/callback',
    return_to='/agents',
):
    """
    动态生成 Cursor authenticator 登录入口 URL。
    注意：服务端会校验 session；直接拼 /sign-up 常被重定向回登录页，
    因此入口用登录页，再由流程点击「注册」进入表单。
    """
    base_url = (base_url or '').strip()
    # 统一落到登录根路径（去掉误配的 /sign-up）
    if 'authenticator.cursor.sh' in base_url:
        base_url = 'https://authenticator.cursor.sh/'
    elif not base_url.endswith('/'):
        base_url = base_url + '/'

    state_payload = {
        'returnTo': return_to,
        'nonce': str(uuid.uuid4()),
    }
    # 与线上一致：state 先 JSON，再整体做一次 urlencode（由 urlencode 完成）
    state_json = json.dumps(state_payload, separators=(',', ':'))

    random_session_suffix = uuid.uuid4().hex[:21].upper()
    authorization_session_id = f'01KZ5{random_session_suffix}'[:26]

    query_params = {
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'state': state_json,
        'authorization_session_id': authorization_session_id,
    }
    return f'{base_url}?{urllib.parse.urlencode(query_params)}'
