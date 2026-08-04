import os
import threading


RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Results')
TOKEN_FILE = os.path.join(RESULTS_DIR, 'outlook_token.txt')
REGISTERED_FILE = os.path.join(RESULTS_DIR, 'project_registered.txt')
FAILED_FILE = os.path.join(RESULTS_DIR, 'project_register_failed.txt')


def _ensure_results_dir():
    os.makedirs(RESULTS_DIR, exist_ok=True)


def _read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        return [line.strip() for line in f if line.strip()]


def _email_from_result_line(line):
    if '---' in line:
        return line.split('---', 1)[0].strip().lower()
    if ':' in line:
        return line.split(':', 1)[0].strip().lower()
    return line.strip().lower()


def load_used_emails(include_failed=False):
    """已成功用于项目注册的邮箱集合。失败默认不占用，可重试。"""
    used = set()
    paths = (REGISTERED_FILE,) if not include_failed else (REGISTERED_FILE, FAILED_FILE)
    for path in paths:
        for line in _read_lines(path):
            email = _email_from_result_line(line)
            if email:
                used.add(email)
    return used


def parse_token_line(line):
    """
    outlook_token.txt 格式:
    email---password---refresh_token---access_token---expire_at
    """
    parts = line.split('---')
    if len(parts) < 5:
        return None
    email, password, refresh_token, access_token, expire_at = parts[0], parts[1], parts[2], parts[3], parts[4]
    try:
        expire_ts = float(expire_at)
    except ValueError:
        expire_ts = 0.0
    return {
        'email': email.strip(),
        'password': password,
        'refresh_token': refresh_token,
        'access_token': access_token,
        'expire_at': expire_ts,
    }


def load_available_accounts(include_failed_as_used=False):
    """返回未占用且带 Token 的账号列表（按文件顺序）。"""
    _ensure_results_dir()
    used = load_used_emails(include_failed=include_failed_as_used)
    accounts = []
    skipped = []
    for line in _read_lines(TOKEN_FILE):
        account = parse_token_line(line)
        if not account:
            continue
        if account['email'].lower() in used:
            skipped.append(account['email'])
            continue
        accounts.append(account)
    return accounts, skipped


def find_account_by_email(email):
    """从 outlook_token.txt 按邮箱查找账号（含 token）。"""
    email = (email or '').strip().lower()
    if not email:
        return None
    for line in _read_lines(TOKEN_FILE):
        account = parse_token_line(line)
        if account and account['email'].lower() == email:
            return account
    return None


class MailboxPool:
    """线程安全的邮箱池。"""

    def __init__(self, include_failed_as_used=False):
        self._lock = threading.Lock()
        self._accounts, self._skipped = load_available_accounts(
            include_failed_as_used=include_failed_as_used
        )
        self._index = 0

    def acquire(self):
        with self._lock:
            if self._index >= len(self._accounts):
                return None
            account = self._accounts[self._index]
            self._index += 1
            return account

    def remaining(self):
        with self._lock:
            return max(0, len(self._accounts) - self._index)

    def skipped(self):
        return list(self._skipped)


def append_success(email, outlook_password, project_password):
    _ensure_results_dir()
    with open(REGISTERED_FILE, 'a', encoding='utf-8') as f:
        f.write(f"{email}---{outlook_password}---{project_password}\n")


def append_failure(email, step, reason, url=''):
    _ensure_results_dir()
    safe_reason = str(reason).replace('\n', ' ').strip()
    safe_url = str(url).replace('\n', ' ').strip()
    with open(FAILED_FILE, 'a', encoding='utf-8') as f:
        f.write(f"{email}---{step}---{safe_reason}---{safe_url}\n")
