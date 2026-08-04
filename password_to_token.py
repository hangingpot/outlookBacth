"""
用已有邮箱帐号密码换取 OAuth Token，写入 Results/outlook_token.txt。

读取来源（按顺序合并，去重）：
  - Results/logged_email.txt
  - Results/unlogged_email.txt
格式：email: password  或  email---password

用法：
  python password_to_token.py
"""
import os
import json
from get_token import get_access_token
from controllers.patchright_controller import PatchrightController
from controllers.playwright_controller import PlaywrightController


RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Results')
TOKEN_FILE = os.path.join(RESULTS_DIR, 'outlook_token.txt')
SOURCES = (
    os.path.join(RESULTS_DIR, 'logged_email.txt'),
    os.path.join(RESULTS_DIR, 'unlogged_email.txt'),
)


def parse_account_line(line):
    line = line.strip()
    if not line:
        return None
    if '---' in line:
        parts = line.split('---', 1)
    elif ':' in line:
        parts = line.split(':', 1)
    else:
        return None
    email, password = parts[0].strip(), parts[1].strip()
    if not email or not password or '@' not in email:
        return None
    return email, password


def load_accounts():
    seen = set()
    accounts = []
    for path in SOURCES:
        if not os.path.exists(path):
            continue
        with open(path, 'r', encoding='utf-8') as f:
            for line in f:
                parsed = parse_account_line(line)
                if not parsed:
                    continue
                email, password = parsed
                key = email.lower()
                if key in seen:
                    continue
                seen.add(key)
                accounts.append((email, password))
    return accounts


def load_existing_token_emails():
    existing = set()
    if not os.path.exists(TOKEN_FILE):
        return existing
    with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or '---' not in line:
                continue
            existing.add(line.split('---', 1)[0].strip().lower())
    return existing


def append_token(email, password, refresh_token, access_token, expire_at):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(TOKEN_FILE, 'a', encoding='utf-8') as f:
        f.write(f'{email}---{password}---{refresh_token}---{access_token}---{expire_at}\n')


def main():
    with open('config.json', 'r', encoding='utf-8') as f:
        data = json.load(f)

    accounts = load_accounts()
    if not accounts:
        print('[password_to_token] - 未找到帐号。请先有 Results/logged_email.txt 或 unlogged_email.txt')
        return 1

    existing = load_existing_token_emails()
    pending = [(e, p) for e, p in accounts if e.lower() not in existing]
    if not pending:
        print('[password_to_token] - 所有帐号已有 Token，无需转换')
        return 0

    print(f'[password_to_token] - 待转换 {len(pending)} 个（已跳过已有 Token {len(accounts) - len(pending)} 个）')

    choose = data.get('choose_browser')
    if choose == 'patchright':
        controller = PatchrightController()
    elif choose == 'playwright':
        controller = PlaywrightController()
    else:
        print('不支持的浏览器类型')
        return 1

    ok = 0
    fail = 0
    try:
        for email, password in pending:
            page = None
            try:
                page = controller.get_thread_page()
                # get_access_token 的 email 参数：完整邮箱时内部会识别
                local = email.split('@', 1)[0]
                result = get_access_token(page, local, password=password)
                if result[0]:
                    refresh_token, access_token, expire_at = result
                    append_token(email, password, refresh_token, access_token, expire_at)
                    print(f'[password_to_token: Success] - {email}')
                    ok += 1
                else:
                    print(f'[password_to_token: Fail] - {email}（检查 Azure 是否已启用个人帐户，以及帐号密码是否正确）')
                    fail += 1
            except Exception as e:
                print(f'[password_to_token: Error] - {email}: {e}')
                fail += 1
            finally:
                controller.clean_up(page, 'done_browser')
    finally:
        controller.clean_up(type='all_browser')

    print(f'\n[password_to_token: Result] - 成功 {ok}, 失败 {fail}')
    return 0 if fail == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
