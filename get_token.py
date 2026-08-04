import json
import base64
import string
import hashlib
import secrets
import requests
from datetime import datetime
from urllib.request import getproxies
from urllib.parse import quote, parse_qs
from account_protection import maybe_handle_account_protection

def get_proxy():
    proxies = getproxies()
    http_proxy = proxies.get('http') or proxies.get('https')
    if http_proxy:
        return {"http": http_proxy, "https": http_proxy}
    return {"http": None, "https": None}

def generate_code_verifier(length=128):
    alphabet = string.ascii_letters + string.digits + '-._~'
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def generate_code_challenge(code_verifier):
    sha256_hash = hashlib.sha256(code_verifier.encode()).digest()
    return base64.urlsafe_b64encode(sha256_hash).decode().rstrip('=')

def _click_if_visible(page, selectors, timeout=3000):
    for sel in selectors:
        try:
            loc = page.locator(sel)
            if loc.count() > 0 and loc.first.is_visible():
                loc.first.click(timeout=timeout)
                return True
        except Exception:
            continue
    return False


def _fill_password(page, password, timeout_ms=20000):
    """等待并填写密码框，兼容新旧微软登录页。"""
    selectors = [
        'input[name="passwd"]',
        'input[type="password"]',
        '#passwordEntry',
        'input[placeholder*="密码"]',
        'input[placeholder*="Password"]',
        'input[aria-label*="密码"]',
        'input[aria-label*="Password"]',
    ]
    deadline = datetime.now().timestamp() + timeout_ms / 1000
    while datetime.now().timestamp() < deadline:
        # 若出现「使用密码」入口先点掉（跳过通行密钥）
        _click_if_visible(page, [
            'span:has-text("使用密码")',
            'button:has-text("使用密码")',
            'a:has-text("使用密码")',
            'span:has-text("Use your password")',
            'button:has-text("Use your password")',
            '#idA_PWD_SwitchToPassword',
        ], timeout=1500)

        for sel in selectors:
            try:
                loc = page.locator(sel)
                if loc.count() == 0:
                    continue
                box = loc.first
                if not box.is_visible():
                    continue
                box.click(timeout=3000)
                box.fill('')
                box.fill(password)
                page.wait_for_timeout(300)
                # 点下一步 / 登录
                if not _click_if_visible(page, [
                    '#idSIButton9',
                    'input[type="submit"]',
                    'button[type="submit"]',
                    'button:has-text("登录")',
                    'button:has-text("Sign in")',
                    'button:has-text("Next")',
                    'button:has-text("下一步")',
                ], timeout=5000):
                    box.press('Enter')
                print('[OAuth] - 已自动填入密码')
                return True
            except Exception:
                continue
        page.wait_for_timeout(400)
    print('[OAuth] - 未找到密码输入框')
    return False


def handle_oauth2_form(page, email, attempt, password=None):
    """填写微软登录/同意页。password 传入时会自动输入密码。"""
    try:
        # 邮箱：login_hint 常已预填到隐藏域，只处理可见输入框
        login_input = page.locator(
            'input[name="loginfmt"]:not([type="hidden"]), '
            'input[type="email"]:visible, '
            '#i0116:visible'
        )
        try:
            if login_input.count() > 0:
                login_input.first.wait_for(state='visible', timeout=5000)
                login_input.first.fill(email)
                page.wait_for_timeout(400)
                if not _click_if_visible(page, [
                    '#idSIButton9',
                    'input[type="submit"]',
                    'button[type="submit"]',
                    'button:has-text("Next")',
                    'button:has-text("下一步")',
                ], timeout=7000):
                    login_input.first.press('Enter')
                print(f'[OAuth] - 已填入邮箱 {email}')
                page.wait_for_timeout(1000)
            else:
                print('[OAuth] - 邮箱已预填，跳过邮箱步骤')
        except Exception as e:
            print(f'[OAuth] - 填邮箱跳过/失败: {e}')

        # 账户选择页：点匹配邮箱
        try:
            tile = page.locator(f'[data-test-id="{email}"], [data-testid="accountTile"]').filter(has_text=email)
            if tile.count() > 0:
                tile.first.click(timeout=5000)
                page.wait_for_timeout(800)
        except Exception:
            pass

        # 自动输入密码
        if password:
            _fill_password(page, password, timeout_ms=25000)
            page.wait_for_timeout(1000)

        # 「保护帐户 / 验证身份」备用邮箱
        if not maybe_handle_account_protection(page):
            print('[OAuth] - 备用邮箱验证失败')
            return

        # 「保持登录状态？」——优先点是
        try:
            page.wait_for_timeout(500)
            if page.get_by_text('保持登录', exact=False).count() > 0 or page.get_by_text('Stay signed in', exact=False).count() > 0:
                _click_if_visible(page, ['#idSIButton9', 'button:has-text("是")', 'button:has-text("Yes")'], timeout=5000)
                page.wait_for_timeout(500)
            else:
                _click_if_visible(page, ['#idSIButton9'], timeout=2000)
        except Exception:
            pass

        # 应用同意
        consent_btn = page.locator(
            '[data-testid="appConsentPrimaryButton"], '
            'input[type="submit"][value*="Accept"], '
            'button:has-text("接受"), '
            'button:has-text("Accept")'
        )
        timeout_val = 2500 if attempt > 0 else 20000
        try:
            consent_btn.first.wait_for(state='visible', timeout=timeout_val)
            consent_btn.first.click(timeout=10000)
            print('[OAuth] - 已点击同意授权')
        except Exception:
            pass

        # 同意前后再扫一次保护帐户页（有时会延后出现）
        maybe_handle_account_protection(page)
    except Exception as e:
        print(f'[OAuth] - 表单处理异常: {e}')

    # 页面可见错误（便于排查 unauthorized_client 等）
    try:
        for text in (
            'unauthorized_client',
            'AADSTS',
            '不存在',
            '无法登录',
            'account or password is incorrect',
            '帐户或密码不正确',
            '密码不正确',
        ):
            loc = page.get_by_text(text, exact=False)
            if loc.count() > 0:
                snippet = loc.first.inner_text(timeout=1000)
                print(f'[OAuth: PageError] - {snippet[:200]}')
                break
    except Exception:
        pass


def refresh_access_token(refresh_token, client_id=None, scopes=None):
    """用 refresh_token 换取新的 access_token。成功返回 (access_token, expire_at)，失败返回 (None, None)。"""
    with open('config.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
    oauth = data['oauth2']
    client_id = client_id or oauth['client_id']
    scopes = scopes or oauth['Scopes']
    client_secret = (oauth.get('client_secret') or '').strip()
    form = {
        'client_id': client_id,
        'grant_type': 'refresh_token',
        'refresh_token': refresh_token,
        'scope': ' '.join(scopes),
    }
    if client_secret:
        form['client_secret'] = client_secret
    try:
        response = requests.post(
            'https://login.microsoftonline.com/common/oauth2/v2.0/token',
            data=form,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            proxies=get_proxy(),
            timeout=30,
        )
        payload = response.json()
        if 'access_token' not in payload:
            return None, None
        expire_at = datetime.now().timestamp() + int(payload.get('expires_in', 3600))
        return payload['access_token'], expire_at
    except Exception:
        return None, None


def get_access_token(page, email, max_retries=3, password=None):
    for attempt in range(max_retries):
        result = _try_get_access_token(page, email, attempt, password=password)
        if result[0] is not False:
            return result
    return False, False, False

def _try_get_access_token(page, email, attempt, password=None):
    with open('config.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
    SCOPES = data['oauth2']['Scopes']
    client_id = data['oauth2']['client_id']
    redirect_url = data['oauth2']['redirect_url']
    client_secret = (data['oauth2'].get('client_secret') or '').strip()
    _email_suffix = data['email_suffix']

    # email 可能已是完整地址
    full_email = email if '@' in email else f"{email}{_email_suffix}"

    code_verifier = generate_code_verifier()
    code_challenge = generate_code_challenge(code_verifier)
    params = {
        'client_id': client_id,
        'response_type': 'code',
        'redirect_uri': redirect_url,
        'scope': ' '.join(SCOPES),
        'response_mode': 'query',
        'prompt': 'login' if password else 'select_account',
        'login_hint': full_email,
        'code_challenge': code_challenge,
        'code_challenge_method': 'S256'
    }

    authorize_url = f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?{'&'.join(f'{k}={quote(v)}' for k, v in params.items())}"

    captured_url = None
    captured_error = None

    def on_request(request):
        nonlocal captured_url, captured_error
        url = request.url
        if redirect_url in url and 'code=' in url:
            captured_url = url
        if 'error=' in url and (redirect_url in url or 'login.microsoftonline.com' in url):
            captured_error = url

    page.on("request", on_request)

    try:
        try:
            page.wait_for_timeout(250)
            page.goto(authorize_url, timeout=30000)
        except Exception:
            return False, False, False

        handle_oauth2_form(page, full_email, attempt, password=password)

        # 等待回调；期间若仍停在密码/同意页则补点
        for i in range(400):
            page.wait_for_timeout(100)
            if captured_url:
                break
            if captured_error and 'code=' not in (captured_error or ''):
                if i > 50:
                    print(f'[OAuth: RedirectError] - {captured_error[:300]}')
                    return False, False, False

            if password and i > 0 and i % 30 == 0:
                try:
                    # 密码框还在就再填一次
                    if page.locator('input[name="passwd"], input[type="password"]').count() > 0:
                        _fill_password(page, password, timeout_ms=5000)
                    # 备用邮箱 / 保护帐户
                    maybe_handle_account_protection(page)
                    # 同意按钮还在就点
                    consent = page.locator('[data-testid="appConsentPrimaryButton"]')
                    if consent.count() > 0 and consent.first.is_visible():
                        consent.first.click(timeout=3000)
                    # 保持登录
                    if page.get_by_text('保持登录', exact=False).count() > 0:
                        _click_if_visible(page, ['#idSIButton9'], timeout=2000)
                except Exception:
                    pass
        else:
            return False, False, False

    finally:
        page.remove_listener("request", on_request)

    if not captured_url or 'code=' not in captured_url:
        return False, False, False

    auth_code = parse_qs(captured_url.split('?')[1])['code'][0]

    try:
        token_data = {
            'client_id': client_id,
            'code': auth_code,
            'redirect_uri': redirect_url,
            'grant_type': 'authorization_code',
            'code_verifier': code_verifier,
            'scope': ' '.join(SCOPES),
        }
        if client_secret:
            token_data['client_secret'] = client_secret
        elif not client_secret:
            print('[OAuth] - 警告: config.oauth2.client_secret 为空；Web 平台应用换 Token 通常需要它（AADSTS70002）')

        response = requests.post(
            'https://login.microsoftonline.com/common/oauth2/v2.0/token',
            data=token_data,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            proxies=get_proxy()
        )
        payload = response.json()
        if 'refresh_token' in payload:
            return (
                payload['refresh_token'],
                payload.get('access_token', ''),
                datetime.now().timestamp() + payload['expires_in']
            )
        print(f"[OAuth: TokenExchange] - {payload.get('error_description') or payload}")
    except Exception as e:
        print(f'[OAuth: TokenExchange] - {e}')
        return False, False, False

    return False, False, False