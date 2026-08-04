import random
from datetime import datetime, timezone
from faker import Faker

from utils import generate_strong_password
from email_otp import poll_otp
from mailbox_pool import append_success, append_failure


class ProjectRegisterFlow:
    """按 config.project_register.flow 编排的项目注册流程。"""

    def __init__(self, controller, project_cfg):
        self.controller = controller
        self.cfg = project_cfg
        self.selectors = project_cfg.get('selectors') or {}
        self.otp_cfg = project_cfg.get('otp') or {}
        self.phone_cfg = project_cfg.get('phone') or {}
        self.step_timeout_ms = int(project_cfg.get('step_timeout_ms') or 30000)
        self.max_human_retries = int(project_cfg.get('max_human_check_retries') or 3)
        self.fake = Faker()
        self.project_password = None
        self.current_step = None
        self._otp_started_at = None

    def run(self, page, account):
        self.controller.reset_last_pos()
        self.project_password = generate_strong_password()
        email = account['email']
        register_url = self.cfg['register_url']

        try:
            page.goto(register_url, timeout=self.step_timeout_ms, wait_until='domcontentloaded')
            page.wait_for_timeout(1500)
            print(f"[ProjectRegister: Debug] - 打开后 url={page.url}")
            self._debug_probe_selectors(page, 'after_goto')
        except Exception as e:
            return self._fail(email, 'goto', f'打开注册页失败: {e}', page)

        for step in self.cfg.get('flow') or []:
            self.current_step = step
            print(f"[ProjectRegister: Debug] - 开始步骤 {step}")
            self._debug_probe_selectors(page, f'before_{step}')
            handler = getattr(self, f'step_{step}', None)
            if handler is None:
                return self._fail(email, step, f'未知步骤: {step}', page)
            try:
                ok = handler(page, account)
            except Exception as e:
                self._debug_probe_selectors(page, f'error_{step}')
                return self._fail(email, step, str(e), page)
            if not ok:
                return False
            print(f"[ProjectRegister: Debug] - 步骤完成 {step}")

        append_success(email, account['password'], self.project_password)
        print(f"[ProjectRegister: Success] - {email}")
        return True

    def _fail(self, email, step, reason, page=None):
        url = ''
        try:
            if page is not None:
                url = page.url
        except Exception:
            pass
        append_failure(email, step, reason, url)
        print(f"[ProjectRegister: Fail] - {email} @ {step}: {reason} | url={url}")
        return False

    def _debug_probe_selectors(self, page, tag=''):
        """打印配置选择器是否命中（count / visible）。"""
        print(f"[ProjectRegister: Element] ----- probe ({tag}) -----")
        try:
            print(f"[ProjectRegister: Element] page.url = {page.url}")
        except Exception:
            pass
        for key, selector in (self.selectors or {}).items():
            if not selector:
                print(f"[ProjectRegister: Element] {key}: (未配置)")
                continue
            try:
                loc = page.locator(selector)
                count = loc.count()
                visible = False
                if count > 0:
                    try:
                        visible = loc.first.is_visible()
                    except Exception:
                        visible = False
                status = '可见' if visible else ('存在但隐藏' if count > 0 else '未找到')
                print(f"[ProjectRegister: Element] {key}: count={count}, {status} | sel={selector}")
            except Exception as e:
                print(f"[ProjectRegister: Element] {key}: 查询异常 {e} | sel={selector}")
        print(f"[ProjectRegister: Element] ----- end ({tag}) -----")

    def _loc(self, page, key):
        selector = self.selectors.get(key)
        if not selector:
            raise RuntimeError(f'缺少选择器配置: selectors.{key}')
        loc = page.locator(selector)
        try:
            count = loc.count()
            visible = loc.first.is_visible() if count > 0 else False
            print(f"[ProjectRegister: Element] 取用 {key}: count={count}, visible={visible} | sel={selector}")
        except Exception as e:
            print(f"[ProjectRegister: Element] 取用 {key}: 查询异常 {e} | sel={selector}")
        return loc

    def _wait_visible(self, locator, timeout=None):
        timeout = timeout or self.step_timeout_ms
        try:
            count = locator.count()
            print(f"[ProjectRegister: Element] wait_visible 前 count={count}, timeout={timeout}ms")
        except Exception:
            pass
        locator.first.wait_for(state='visible', timeout=timeout)
        print("[ProjectRegister: Element] wait_visible 成功")

    def step_click_signup_link(self, page, account):
        """登录页点击「注册 / Sign up」BrandedLink，进入注册表单。"""
        btn = self._loc(page, 'signup_link')
        self._wait_visible(btn)
        self.controller.smooth_click(page, btn.first)
        page.wait_for_timeout(random.randint(800, 1500))
        print(f"[ProjectRegister: Debug] - signup 点击后 url={page.url}")
        return True

    def step_fill_profile(self, page, account):
        last_name = self.fake.last_name()
        first_name = self.fake.first_name()
        email = account['email']

        last = self._loc(page, 'last_name')
        first = self._loc(page, 'first_name')
        email_input = self._loc(page, 'email')

        self._wait_visible(last)
        self.controller.smooth_type(page, last.first, last_name)
        self.controller.wait_random_ratio(page, 0.02)
        self._wait_visible(first)
        self.controller.smooth_type(page, first.first, first_name)
        self.controller.wait_random_ratio(page, 0.02)
        self._wait_visible(email_input)
        self.controller.smooth_type(page, email_input.first, email)
        return True

    def step_set_password(self, page, account):
        pwd = self._loc(page, 'password')
        self._wait_visible(pwd)
        self.controller.smooth_type(page, pwd.first, self.project_password)

        confirm_sel = self.selectors.get('password_confirm')
        if confirm_sel:
            confirm = page.locator(confirm_sel)
            if confirm.count() > 0:
                self.controller.smooth_type(page, confirm.first, self.project_password)
        return True

    def step_click_continue(self, page, account):
        btn = self._loc(page, 'continue_button')
        self._wait_visible(btn)
        self.controller.smooth_click(page, btn.first)
        page.wait_for_timeout(random.randint(800, 1500))
        return True

    def step_click_magic_code(self, page, account):
        btn = self._loc(page, 'magic_code_button')
        self._wait_visible(btn)
        self.controller.smooth_click(page, btn.first)
        # 点击后开始记时，后续 OTP 尽量只收新邮件
        self._otp_started_at = datetime.now(timezone.utc)
        page.wait_for_timeout(random.randint(800, 1500))
        return True

    def step_human_check(self, page, account):
        return self.handle_human_verification(page, account)

    def _turnstile_iframe_locator(self, page):
        """定位 Cloudflare Turnstile iframe（不依赖 iframe 内部 Shadow DOM）。"""
        iframe_sel = self.selectors.get('turnstile_iframe') or (
            'iframe[src*="challenges.cloudflare.com"], '
            'iframe[title*="Cloudflare"], '
            '#cf-turnstile iframe'
        )
        return page.locator(iframe_sel)

    def _has_turnstile_token(self, page):
        sel = self.selectors.get('turnstile_response') or (
            'input[name="cf-turnstile-response"], textarea[name="cf-turnstile-response"]'
        )
        try:
            loc = page.locator(sel)
            count = loc.count()
            for i in range(count):
                val = loc.nth(i).input_value(timeout=1000) or ''
                if val.strip():
                    print(f"[ProjectRegister: HumanCheck] - 已拿到 turnstile token (len={len(val)})")
                    return True
        except Exception:
            pass
        return False

    def _human_check_passed(self, page):
        """以 token / 下游按钮可点 作为通过信号（不依赖 iframe 内 checkbox）。"""
        if self._has_turnstile_token(page):
            return True
        for key in ('continue_button', 'magic_code_button'):
            sel = self.selectors.get(key)
            if not sel:
                continue
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible() and loc.first.is_enabled():
                    return True
            except Exception:
                pass
        return False

    def _debug_turnstile(self, page, tag=''):
        print(f"[ProjectRegister: HumanCheck] ----- turnstile probe ({tag}) -----")
        try:
            host_sel = self.selectors.get('turnstile_host') or '#cf-turnstile'
            host = page.locator(host_sel)
            print(f"[ProjectRegister: HumanCheck] host count={host.count()}")
            iframes = self._turnstile_iframe_locator(page)
            n = iframes.count()
            print(f"[ProjectRegister: HumanCheck] cf iframe count={n}")
            for i in range(min(n, 3)):
                el = iframes.nth(i)
                try:
                    box = el.bounding_box()
                    src = el.get_attribute('src') or ''
                    title = el.get_attribute('title') or ''
                    print(
                        f"[ProjectRegister: HumanCheck] iframe[{i}] "
                        f"box={box} title={title[:60]!r} src={src[:80]!r}"
                    )
                except Exception as e:
                    print(f"[ProjectRegister: HumanCheck] iframe[{i}] err={e}")
            print(f"[ProjectRegister: HumanCheck] has_token={self._has_turnstile_token(page)}")
        except Exception as e:
            print(f"[ProjectRegister: HumanCheck] probe err={e}")
        print(f"[ProjectRegister: HumanCheck] ----- end ({tag}) -----")

    def _click_turnstile_widget(self, page):
        """直接点击 #cf-turnstile 容器（左侧勾选区域）。"""
        host_sel = self.selectors.get('turnstile_host') or '#cf-turnstile'
        host = page.locator(host_sel).first
        host.wait_for(state='visible', timeout=self.step_timeout_ms)
        box = None
        for _ in range(10):
            box = host.bounding_box()
            if box and box.get('width', 0) >= 20 and box.get('height', 0) >= 20:
                break
            page.wait_for_timeout(400)
        if not box or box.get('width', 0) < 20:
            raise RuntimeError(f'Turnstile host 无有效 bounding_box: {box}')

        # 距左边 10~30px，距上边 15~40px
        tx = box['x'] + random.uniform(10, 30)
        ty = box['y'] + random.uniform(15, 40)
        print(f"[ProjectRegister: HumanCheck] - 坐标点击 #cf-turnstile ({tx:.0f},{ty:.0f}) box={box}")
        self.controller.smooth_move_to(page, tx, ty, steps=random.randint(10, 18))
        page.wait_for_timeout(random.randint(120, 280))
        page.mouse.click(tx, ty)
        self.controller.set_last_pos(tx, ty)

    def handle_human_verification(self, page, account):
        host_sel = self.selectors.get('turnstile_host') or '#cf-turnstile'

        for attempt in range(self.max_human_retries + 1):
            self._debug_turnstile(page, f'attempt_{attempt + 1}')

            # 若已有 token，直接过
            if self._human_check_passed(page):
                print("[ProjectRegister: HumanCheck] - 已通过（无需再点）")
                return True

            try:
                host = page.locator(host_sel)
                host.first.wait_for(state='attached', timeout=self.step_timeout_ms)
            except Exception:
                if attempt == 0:
                    page.wait_for_timeout(1500)
                    continue
                return self._fail(account['email'], 'human_check', '未找到 #cf-turnstile', page)

            try:
                self._click_turnstile_widget(page)

                # 轮询 token / 下游按钮
                for _ in range(12):
                    page.wait_for_timeout(500)
                    if self._human_check_passed(page):
                        print(f"[ProjectRegister: HumanCheck] - 第{attempt + 1}次通过")
                        return True

                print(f"[ProjectRegister: HumanCheck] - 第{attempt + 1}次点击后未拿到 token")
            except Exception as e:
                print(f"[ProjectRegister: HumanCheck] - 第{attempt + 1}次失败: {e}")
                page.wait_for_timeout(random.randint(1000, 2000))

        return self._fail(account['email'], 'human_check', '真人验证超过最大重试次数', page)

    def step_submit_otp(self, page, account):
        started = self._otp_started_at or datetime.now(timezone.utc)
        try:
            code = poll_otp(account, self.otp_cfg, started_at=started)
        except Exception as e:
            return self._fail(account['email'], 'submit_otp', str(e), page)

        if not code:
            return self._fail(account['email'], 'submit_otp', '验证码为空', page)

        otp_sel = self.selectors.get('otp_inputs') or 'input[data-index]'
        inputs = page.locator(otp_sel)
        try:
            inputs.first.wait_for(state='visible', timeout=self.step_timeout_ms)
        except Exception as e:
            return self._fail(account['email'], 'submit_otp', f'验证码输入框不可见: {e}', page)

        digits = ''.join(ch for ch in code if ch.isdigit())
        count = inputs.count()
        if count >= len(digits) and count > 1:
            for i, ch in enumerate(digits):
                box = page.locator(f'input[data-index="{i}"]')
                if box.count() == 0:
                    box = inputs.nth(i)
                self.controller.smooth_click(page, box.first)
                box.first.fill('')
                box.first.type(ch, delay=random.randint(40, 100))
        else:
            # 单框或回退：往第一个输入框键入整串
            self.controller.smooth_type(page, inputs.first, digits)

        page.wait_for_timeout(random.randint(500, 1000))

        # 若存在继续按钮则点击；部分站点输入满 6 位自动提交
        continue_sel = self.selectors.get('continue_button')
        if continue_sel:
            btn = page.locator(continue_sel)
            try:
                if btn.count() > 0 and btn.first.is_visible():
                    self.controller.smooth_click(page, btn.first)
                    page.wait_for_timeout(random.randint(1000, 2000))
            except Exception:
                pass

        print(f"[ProjectRegister: OTP] - {account['email']} 已填入验证码")
        return True

    def step_fill_phone(self, page, account):
        if not self.phone_cfg.get('enabled'):
            print(f"[ProjectRegister: Phone] - 已跳过（phone.enabled=false，待接码平台）")
            return True
        # 预留：启用后填写 country_code / local_number
        return self._fail(account['email'], 'fill_phone', '手机号接码尚未实现', page)

    def step_fetch_otp(self, page, account):
        """可选独立步骤：只拉取验证码，写入 account['_otp']。"""
        started = self._otp_started_at or datetime.now(timezone.utc)
        try:
            account['_otp'] = poll_otp(account, self.otp_cfg, started_at=started)
            return True
        except Exception as e:
            return self._fail(account['email'], 'fetch_otp', str(e), page)
