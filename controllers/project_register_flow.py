import random
import re
import time
from datetime import datetime, timezone
from faker import Faker

from utils import generate_strong_password
from email_otp import poll_otp
from mailbox_pool import append_success, append_failure


class ProjectRegisterFlow:
    """按 config.project_register.flow 编排的项目注册流程（拟人节奏对齐 Outlook 注册）。"""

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
        self._flow_started_at = None
        # 登录可能 target=_blank 开新页，后续步骤用 active page
        self.page = None

    def _human_pause(self, page, min_ratio, delta=0.02):
        """与 Outlook 注册相同：按 bot_protection_wait 比例随机停顿。"""
        self.controller.wait_random_ratio(page, min_ratio, delta=delta)

    def _ensure_min_dwell(self, page):
        """关键提交前保证页面停留不少于 bot_protection_wait（仿 Outlook）。"""
        if not self._flow_started_at:
            return
        elapsed = time.time() - self._flow_started_at
        need = self.controller.wait_time / 1000.0
        if elapsed < need:
            remain_ms = int((need - elapsed) * 1000)
            print(f"[ProjectRegister: Human] - 最短停留补足 {remain_ms}ms")
            page.wait_for_timeout(remain_ms)

    def _prepare_locator(self, page, locator):
        """点击/输入前：滚入视口 + 短停顿（仿人工找控件）。"""
        try:
            locator.first.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        page.wait_for_timeout(random.randint(120, 380))

    def _resolve_home_url(self):
        """官网入口：cursor.com → 点登录 → 服务端发 authenticator session。"""
        home = (self.cfg.get('home_url') or '').strip()
        if home:
            return home
        # 兼容旧配置：register_url 若已是官网则沿用
        legacy = (self.cfg.get('register_url') or '').strip()
        if legacy and 'authenticator.cursor.sh' not in legacy and 'authenticate.cursor.sh' not in legacy:
            return legacy
        return 'https://cursor.com/'

    def run(self, page, account):
        self.controller.reset_last_pos()
        self.project_password = generate_strong_password()
        self.page = page
        email = account['email']
        home_url = self._resolve_home_url()

        try:
            print(f'[ProjectRegister] - 打开官网: {home_url}')
            page.goto(home_url, timeout=self.step_timeout_ms, wait_until='domcontentloaded')
            try:
                page.wait_for_load_state('networkidle', timeout=15000)
            except Exception:
                page.wait_for_timeout(1500)
            self._flow_started_at = time.time()
            self._human_pause(page, 0.06)
            print(f'[ProjectRegister: Debug] - 打开后 url={page.url}')
        except Exception as e:
            return self._fail(email, 'goto', f'打开官网失败: {e}', page)

        for step in self.cfg.get('flow') or []:
            self.current_step = step
            page = self.page
            print(f'[ProjectRegister: Debug] - 开始步骤 {step}')
            self._debug_probe_selectors(page, f'before_{step}')
            self._human_pause(page, 0.02)
            handler = getattr(self, f'step_{step}', None)
            if handler is None:
                return self._fail(email, step, f'未知步骤: {step}', page)
            try:
                ok = handler(page, account)
            except Exception as e:
                self._debug_probe_selectors(self.page, f'error_{step}')
                return self._fail(email, step, str(e), self.page)
            if not ok:
                return False
            print(f'[ProjectRegister: Debug] - 步骤完成 {step}')

        append_success(email, account['password'], self.project_password)
        print(f'[ProjectRegister: Success] - {email}')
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

    def _is_signup_form(self, page):
        try:
            last = page.locator(self.selectors.get('last_name') or 'input[name="last_name"]')
            return last.count() > 0 and last.first.is_visible()
        except Exception:
            return False

    def _is_authenticator_login(self, page):
        url = (page.url or '').lower()
        return 'authenticator.cursor.sh' in url and '/sign-up' not in url

    def _page_snapshot(self, page, limit=280):
        """失败诊断：标题 + 可见文本摘要。"""
        title, text = '', ''
        try:
            title = page.title() or ''
        except Exception:
            pass
        try:
            text = page.locator('body').inner_text(timeout=3000) or ''
        except Exception:
            try:
                text = page.content()[:limit]
            except Exception:
                text = ''
        text = ' '.join(text.split())
        if len(text) > limit:
            text = text[:limit] + '…'
        return title, text

    def _looks_like_cloudflare(self, page):
        title, text = self._page_snapshot(page, limit=400)
        blob = f'{title} {text}'.lower()
        markers = (
            'just a moment',
            'checking your browser',
            'attention required',
            'cf-browser-verification',
            'challenge-platform',
            'enable javascript and cookies',
            'cloudflare',
        )
        hit = any(m in blob for m in markers)
        if hit:
            print(f'[ProjectRegister: Debug] - 疑似 Cloudflare/拦截页 title={title!r} text={text[:160]!r}')
        return hit

    def _wait_authenticator_ready(self, page, timeout_ms=None):
        """等到 authenticator 登录页（带 authorization_session_id）。"""
        timeout_ms = timeout_ms or max(self.step_timeout_ms, 45000)
        deadline = time.time() + timeout_ms / 1000.0
        while time.time() < deadline:
            url = page.url or ''
            if 'authenticate.cursor.sh' in url:
                raise RuntimeError(f'进入了错误域名 authenticate.cursor.sh: {url}')
            if 'authenticator.cursor.sh' in url:
                if self._looks_like_cloudflare(page):
                    page.wait_for_timeout(1500)
                    continue
                if 'authorization_session_id=' in url or self._find_signup_locator(page) is not None:
                    try:
                        page.wait_for_load_state('domcontentloaded', timeout=5000)
                    except Exception:
                        pass
                    print(f'[ProjectRegister: Debug] - 已到 authenticator 登录页 url={url}')
                    return True
            page.wait_for_timeout(500)
        raise RuntimeError(f'等待 authenticator 登录页超时: {page.url}')

    def _find_login_locator(self, page):
        """官网「登录 / Sign in」：a.btn--quinary[href=/dashboard]。"""
        selectors = []
        cfg = (self.selectors.get('login_link') or '').strip()
        if cfg:
            selectors.extend([p.strip() for p in cfg.split(',') if p.strip()])
        selectors.extend([
            'a.btn--quinary[href="/dashboard"]',
            'a.btn--quinary[href*="/dashboard"]',
            'a[href="/dashboard"].btn--quinary',
        ])
        seen = set()
        for sel in selectors:
            if sel in seen:
                continue
            seen.add(sel)
            try:
                loc = page.locator(sel)
                n = loc.count()
            except Exception:
                continue
            for i in range(n):
                item = loc.nth(i)
                try:
                    if item.is_visible():
                        href = item.get_attribute('href') or ''
                        print(f'[ProjectRegister: Element] login 命中 sel={sel} href={href!r}')
                        return item
                except Exception:
                    continue

        for pattern in (r'登录', r'sign\s*in', r'log\s*in'):
            try:
                loc = page.get_by_role('link', name=re.compile(pattern, re.I))
                n = loc.count()
            except Exception:
                continue
            for i in range(n):
                item = loc.nth(i)
                try:
                    href = (item.get_attribute('href') or '').lower()
                    if '/dashboard' in href or 'authenticator' in href:
                        if item.is_visible():
                            print(f'[ProjectRegister: Element] login 文案命中 pattern={pattern!r} href={href!r}')
                            return item
                except Exception:
                    continue
        return None

    def step_click_login(self, page, account):
        """
        cursor.com 点击「登录」→ 等待跳到
        authenticator.cursor.sh/?client_id=...&authorization_session_id=...
        登录链常带 target=_blank：去掉 target 同页跳；若仍开新标签则切换 self.page。
        """
        if self._is_authenticator_login(page) or self._is_signup_form(page):
            print('[ProjectRegister: Debug] - 已在 authenticator，跳过 click_login')
            return True

        btn = None
        deadline = time.time() + max(self.step_timeout_ms / 1000.0, 30)
        while time.time() < deadline:
            btn = self._find_login_locator(page)
            if btn is not None:
                break
            if self._looks_like_cloudflare(page):
                page.wait_for_timeout(1500)
                continue
            page.wait_for_timeout(600)
            break

        if btn is None:
            title, text = self._page_snapshot(page)
            return self._fail(
                account['email'],
                'click_login',
                f'未找到登录按钮; title={title!r}; body={text!r}',
                page,
            )

        href = ''
        try:
            href = btn.get_attribute('href') or ''
        except Exception:
            pass
        print(f'[ProjectRegister: Debug] - 即将点击登录 href={href!r}')

        try:
            handle = btn.element_handle()
            if handle:
                page.evaluate('(el) => el.removeAttribute("target")', handle)
        except Exception:
            pass

        self._prepare_locator(page, btn)
        self._human_pause(page, 0.04)

        pages_before = list(page.context.pages)
        self.controller.smooth_click(page, btn)

        # 若仍开了新标签（target 未去掉或站点强制），切过去
        page.wait_for_timeout(800)
        new_pages = [p for p in page.context.pages if p not in pages_before]
        if new_pages:
            new_page = new_pages[-1]
            print(f'[ProjectRegister: Debug] - 登录打开新标签 url={new_page.url}')
            try:
                new_page.wait_for_load_state('domcontentloaded', timeout=self.step_timeout_ms)
            except Exception:
                pass
            self.page = new_page
            page = new_page
        else:
            try:
                page.wait_for_load_state('domcontentloaded', timeout=self.step_timeout_ms)
            except Exception:
                pass

        try:
            self._wait_authenticator_ready(page, timeout_ms=max(self.step_timeout_ms, 60000))
        except Exception as e:
            title, text = self._page_snapshot(page)
            return self._fail(
                account['email'],
                'click_login',
                f'{e}; title={title!r}; body={text!r}',
                page,
            )

        self._human_pause(page, 0.05)
        print(f'[ProjectRegister: Debug] - 登录完成 url={page.url}')
        return True

    def _is_good_signup_href(self, href):
        """
        正确：/sign-up?state=...&redirect_uri=...&authorization_session_id=...
        错误：authenticate.cursor.sh/user_management/initiate_login/sign-up?client_id=...
        """
        if not href:
            return False
        h = href.strip().lower()
        if 'authenticate.cursor.sh' in h:
            return False
        if 'user_management/initiate_login' in h:
            return False
        if h.startswith('/sign-up') or 'authenticator.cursor.sh/sign-up' in h:
            return True
        return False

    def _find_signup_locator(self, page):
        """定位 a.BrandedLink → /sign-up?state=...&authorization_session_id=..."""
        candidates = []
        cfg_sel = (self.selectors.get('signup_link') or '').strip()
        if cfg_sel:
            candidates.extend([p.strip() for p in cfg_sel.split(',') if p.strip()])
        candidates.extend([
            'a.BrandedLink[href*="/sign-up"]',
            'a.rt-Text.BrandedLink',
            'a.BrandedLink',
            'a[href^="/sign-up"]',
        ])
        seen = set()
        for sel in candidates:
            if not sel or sel in seen:
                continue
            seen.add(sel)
            try:
                loc = page.locator(sel)
                n = loc.count()
            except Exception:
                continue
            for i in range(n):
                item = loc.nth(i)
                try:
                    href = item.get_attribute('href') or ''
                except Exception:
                    href = ''
                if not self._is_good_signup_href(href):
                    if href:
                        print(f'[ProjectRegister: Element] 跳过错误 signup 链接 href={href!r}')
                    continue
                try:
                    if not item.is_visible():
                        continue
                except Exception:
                    continue
                print(f'[ProjectRegister: Element] signup 命中 sel={sel} href={href!r}')
                return item

        for pattern in (r'注册', r'sign\s*up', r'建立帳戶', r'创建账户'):
            try:
                loc = page.get_by_role('link', name=re.compile(pattern, re.I))
                n = loc.count()
            except Exception:
                continue
            for i in range(n):
                item = loc.nth(i)
                try:
                    href = item.get_attribute('href') or ''
                except Exception:
                    href = ''
                if self._is_good_signup_href(href):
                    print(f'[ProjectRegister: Element] signup 文案命中 pattern={pattern!r} href={href!r}')
                    return item
        return None

    def _goto_signup_from_branded_href(self, page):
        """点不到时：读 BrandedLink.href 同源打开（保留服务端 state/session 编码）。"""
        from urllib.parse import urljoin

        href = None
        try:
            loc = page.locator('a.BrandedLink[href*="/sign-up"], a.BrandedLink')
            for i in range(loc.count()):
                h = loc.nth(i).get_attribute('href') or ''
                if self._is_good_signup_href(h):
                    href = h
                    break
        except Exception:
            href = None
        if not href:
            raise RuntimeError('页面上没有合格的 BrandedLink /sign-up')
        target = urljoin(page.url, href)
        if 'authenticate.cursor.sh' in target:
            raise RuntimeError(f'拒绝错误 signup URL: {target}')
        print(f'[ProjectRegister: Debug] - signup 回退 goto {target}')
        page.goto(target, timeout=self.step_timeout_ms, wait_until='domcontentloaded')
        try:
            page.wait_for_load_state('networkidle', timeout=10000)
        except Exception:
            page.wait_for_timeout(1200)
        print(f'[ProjectRegister: Debug] - signup 回退后 url={page.url}')
        return True

    def step_click_signup_link(self, page, account):
        """authenticator 登录页点击「注册」→ /sign-up?state=...&authorization_session_id=..."""
        if self._is_signup_form(page):
            print('[ProjectRegister: Debug] - 已在注册表单，跳过 click_signup_link')
            return True

        btn = None
        deadline = time.time() + max(self.step_timeout_ms / 1000.0, 30)
        while time.time() < deadline:
            if self._is_signup_form(page):
                return True
            btn = self._find_signup_locator(page)
            if btn is not None:
                break
            if self._looks_like_cloudflare(page):
                page.wait_for_timeout(1500)
                continue
            page.wait_for_timeout(800)
            btn = self._find_signup_locator(page)
            break

        if btn is not None:
            try:
                href = btn.get_attribute('href') or ''
                print(f'[ProjectRegister: Debug] - 即将点击注册 href={href!r}')
            except Exception:
                href = ''
            if href and not self._is_good_signup_href(href):
                btn = None
            else:
                self._prepare_locator(page, btn)
                self._human_pause(page, 0.04)
                self.controller.smooth_click(page, btn)
                try:
                    page.wait_for_url(re.compile(r'authenticator\.cursor\.sh/.*/?sign-up'), timeout=20000)
                except Exception:
                    try:
                        page.wait_for_load_state('domcontentloaded', timeout=15000)
                    except Exception:
                        pass
                self._human_pause(page, 0.05)
                print(f'[ProjectRegister: Debug] - 注册点击后 url={page.url}')
                if 'authenticate.cursor.sh' in (page.url or ''):
                    return self._fail(
                        account['email'],
                        'click_signup_link',
                        f'误入 authenticate 域名: {page.url}',
                        page,
                    )
                if self._is_signup_form(page):
                    return True
                if '/sign-up' in (page.url or ''):
                    page.wait_for_timeout(800)
                    if self._is_signup_form(page):
                        return True

        try:
            self._goto_signup_from_branded_href(page)
        except Exception as e:
            title, text = self._page_snapshot(page)
            return self._fail(
                account['email'],
                'click_signup_link',
                f'无法进入注册页: {e}; title={title!r}; body={text!r}',
                page,
            )

        if self._is_signup_form(page):
            return True

        title, text = self._page_snapshot(page)
        return self._fail(
            account['email'],
            'click_signup_link',
            f'未进入注册表单; url={page.url}; title={title!r}; body={text!r}',
            page,
        )

    def step_fill_profile(self, page, account):
        last_name = self.fake.last_name()
        first_name = self.fake.first_name()
        email = account['email']

        last = self._loc(page, 'last_name')
        first = self._loc(page, 'first_name')
        email_input = self._loc(page, 'email')

        self._wait_visible(last)
        self._prepare_locator(page, last)
        self.controller.smooth_type(page, last.first, last_name)
        self._human_pause(page, 0.02)

        self._wait_visible(first)
        self._prepare_locator(page, first)
        self.controller.smooth_type(page, first.first, first_name)
        self._human_pause(page, 0.02)

        self._wait_visible(email_input)
        self._prepare_locator(page, email_input)
        self.controller.smooth_type(page, email_input.first, email)
        self._human_pause(page, 0.03)
        return True

    def step_set_password(self, page, account):
        pwd = self._loc(page, 'password')
        self._wait_visible(pwd)
        self._prepare_locator(page, pwd)
        self.controller.smooth_type(page, pwd.first, self.project_password)
        self._human_pause(page, 0.03)

        confirm_sel = self.selectors.get('password_confirm')
        if confirm_sel:
            confirm = page.locator(confirm_sel)
            if confirm.count() > 0:
                self._prepare_locator(page, confirm)
                self.controller.smooth_type(page, confirm.first, self.project_password)
                self._human_pause(page, 0.02)
        return True

    def step_click_continue(self, page, account):
        btn = self._loc(page, 'continue_button')
        self._wait_visible(btn)
        self._prepare_locator(page, btn)
        # 仿 Outlook：提交前补足最短停留
        self._ensure_min_dwell(page)
        self._human_pause(page, 0.03)
        self.controller.smooth_click(page, btn.first)
        self._human_pause(page, 0.04)
        return True

    def step_click_magic_code(self, page, account):
        btn = self._loc(page, 'magic_code_button')
        self._wait_visible(btn)
        self._prepare_locator(page, btn)
        self._human_pause(page, 0.03)
        self.controller.smooth_click(page, btn.first)
        self._otp_started_at = datetime.now(timezone.utc)
        self._human_pause(page, 0.04)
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
        """直接点击 #cf-turnstile 容器（左侧勾选区域），轨迹拟人。"""
        host_sel = self.selectors.get('turnstile_host') or '#cf-turnstile'
        host = page.locator(host_sel).first
        host.wait_for(state='visible', timeout=self.step_timeout_ms)
        try:
            host.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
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
        self._human_pause(page, 0.02)
        self.controller.smooth_move_to(page, tx, ty, steps=random.randint(12, 22))
        page.wait_for_timeout(random.randint(150, 350))
        page.mouse.click(tx, ty)
        self.controller.set_last_pos(tx, ty)
        self._human_pause(page, 0.03)

    def handle_human_verification(self, page, account):
        host_sel = self.selectors.get('turnstile_host') or '#cf-turnstile'

        for attempt in range(self.max_human_retries + 1):
            self._debug_turnstile(page, f'attempt_{attempt + 1}')

            if self._human_check_passed(page):
                print("[ProjectRegister: HumanCheck] - 已通过（无需再点）")
                return True

            try:
                host = page.locator(host_sel)
                host.first.wait_for(state='attached', timeout=self.step_timeout_ms)
            except Exception:
                if attempt == 0:
                    self._human_pause(page, 0.05)
                    continue
                return self._fail(account['email'], 'human_check', '未找到 #cf-turnstile', page)

            try:
                self._click_turnstile_widget(page)

                for _ in range(12):
                    page.wait_for_timeout(random.randint(400, 700))
                    if self._human_check_passed(page):
                        print(f"[ProjectRegister: HumanCheck] - 第{attempt + 1}次通过")
                        return True

                print(f"[ProjectRegister: HumanCheck] - 第{attempt + 1}次点击后未拿到 token")
                self._human_pause(page, 0.04)
            except Exception as e:
                print(f"[ProjectRegister: HumanCheck] - 第{attempt + 1}次失败: {e}")
                self._human_pause(page, 0.05)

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

        self._human_pause(page, 0.02)
        digits = ''.join(ch for ch in code if ch.isdigit())
        count = inputs.count()
        if count >= len(digits) and count > 1:
            for i, ch in enumerate(digits):
                box = page.locator(f'input[data-index="{i}"]')
                if box.count() == 0:
                    box = inputs.nth(i)
                self._prepare_locator(page, box)
                self.controller.smooth_click(page, box.first)
                page.wait_for_timeout(random.randint(40, 100))
                box.first.fill('')
                box.first.type(ch, delay=random.randint(50, 130))
                page.wait_for_timeout(random.randint(60, 160))
        else:
            self._prepare_locator(page, inputs)
            self.controller.smooth_type(page, inputs.first, digits)

        self._human_pause(page, 0.03)

        continue_sel = self.selectors.get('continue_button')
        if continue_sel:
            btn = page.locator(continue_sel)
            try:
                if btn.count() > 0 and btn.first.is_visible():
                    self._prepare_locator(page, btn)
                    self.controller.smooth_click(page, btn.first)
                    self._human_pause(page, 0.05)
            except Exception:
                pass

        print(f"[ProjectRegister: OTP] - {account['email']} 已填入验证码")
        return True

    def step_fill_phone(self, page, account):
        if not self.phone_cfg.get('enabled'):
            print(f"[ProjectRegister: Phone] - 已跳过（phone.enabled=false，待接码平台）")
            return True
        return self._fail(account['email'], 'fill_phone', '手机号接码尚未实现', page)

    def step_fetch_otp(self, page, account):
        """可选独立步骤：只拉取验证码，写入 account['_otp']。"""
        started = self._otp_started_at or datetime.now(timezone.utc)
        try:
            account['_otp'] = poll_otp(account, self.otp_cfg, started_at=started)
            return True
        except Exception as e:
            return self._fail(account['email'], 'fetch_otp', str(e), page)
