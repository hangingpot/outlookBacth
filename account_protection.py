"""注册 / OAuth 登录时的「保护帐户 / 备用邮箱验证」共用逻辑。"""
import json
import random
from datetime import datetime, timezone


def load_account_protection_cfg():
    with open('config.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data.get('account_protection') or {}


def _click_next(page):
    next_btn = page.locator(
        '#iNext, #idSIButton9, [data-testid="primaryButton"], '
        'input[type="submit"], button[type="submit"]'
    )
    try:
        if next_btn.count() > 0 and next_btn.first.is_visible():
            next_btn.first.click(timeout=5000)
            return
    except Exception:
        pass
    page.keyboard.press('Enter')


def handle_account_protection(page, controller=None, wait_ms=8000):
    """
    若出现 #EmailAddress（保护帐户 / 验证身份），填写配置备用邮箱并拉码回填。
    未出现该页返回 True；失败返回 False。

    controller: 若传入 BaseBrowserController，优先用 smooth_type / smooth_click。
    """
    # 惰性导入，避免 get_token ↔ account_protection ↔ email_otp 循环依赖
    from mailbox_pool import find_account_by_email
    from email_otp import poll_otp

    cfg = load_account_protection_cfg()
    if not cfg.get('enabled'):
        return True

    recovery_email = (cfg.get('email') or '').strip()
    if not recovery_email:
        print('[Error: AccountProtection] - config.account_protection.email 未配置')
        return False

    email_box = page.locator('#EmailAddress')
    try:
        email_box.first.wait_for(state='visible', timeout=wait_ms)
    except Exception:
        return True

    print(f'[AccountProtection] - 检测到备用邮箱页，填写 {recovery_email}')
    try:
        if controller is not None:
            controller.smooth_type(page, email_box.first, recovery_email)
            controller.wait_random_ratio(page, 0.02)
        else:
            email_box.first.click(timeout=3000)
            email_box.first.fill('')
            email_box.first.fill(recovery_email)
            page.wait_for_timeout(300)
    except Exception as e:
        print(f'[Error: AccountProtection] - 填写邮箱失败: {e}')
        return False

    _click_next(page)
    started_at = datetime.now(timezone.utc)
    page.wait_for_timeout(random.randint(800, 1500))

    account = find_account_by_email(recovery_email)
    if not account:
        print(
            f'[Error: AccountProtection] - {recovery_email} 不在 Results/outlook_token.txt，'
            f'无法自动收验证码。请先保证备用邮箱已有 OAuth Token。'
        )
        return False

    otp_cfg = cfg.get('otp') or {}
    print(f'[AccountProtection] - 开始从 {recovery_email} 拉取验证码 …')
    try:
        code = poll_otp(account, otp_cfg, started_at=started_at, verbose=True)
    except Exception as e:
        print(f'[Error: AccountProtection] - 拉取验证码失败: {e}')
        return False

    print(f'[AccountProtection] - 验证码: {code}')
    code_box = page.locator(
        '#iOttText, input[name="otc"], input[name="iOttText"], '
        'input[aria-label*="代码"], input[aria-label*="code"], input[aria-label*="Code"]'
    )
    try:
        code_box.first.wait_for(state='visible', timeout=15000)
    except Exception as e:
        print(f'[Error: AccountProtection] - 未找到验证码输入框: {e}')
        return False

    try:
        if controller is not None:
            controller.smooth_type(page, code_box.first, code)
            controller.wait_random_ratio(page, 0.02)
        else:
            code_box.first.click(timeout=3000)
            code_box.first.fill('')
            code_box.first.fill(code)
            page.wait_for_timeout(300)
    except Exception as e:
        print(f'[Error: AccountProtection] - 填写验证码失败: {e}')
        return False

    _click_next(page)
    page.wait_for_timeout(random.randint(1000, 2000))
    print('[AccountProtection] - 已提交验证码')
    return True


def maybe_handle_account_protection(page, controller=None):
    """非阻塞：页面已有 #EmailAddress 时处理，否则立刻返回 True。"""
    try:
        loc = page.locator('#EmailAddress')
        if loc.count() == 0 or not loc.first.is_visible():
            return True
    except Exception:
        return True
    return handle_account_protection(page, controller=controller, wait_ms=2000)
