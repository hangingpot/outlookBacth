"""
按邮箱从 Results/outlook_token.txt 取 Token，轮询 Graph 拉取验证码。

用法:
  python project_register.py iwrsrllgx7esuq@outlook.com
  python project_register.py          # 使用 config.project_register.target_email
"""
import json
import sys

from mailbox_pool import parse_token_line, TOKEN_FILE, _read_lines
from email_otp import poll_otp


def load_config():
    with open('config.json', 'r', encoding='utf-8') as f:
        return json.load(f)


def find_account(email):
    email = (email or '').strip().lower()
    if not email:
        return None
    for line in _read_lines(TOKEN_FILE):
        account = parse_token_line(line)
        if account and account['email'].lower() == email:
            return account
    return None


def main():
    data = load_config()
    project_cfg = data.get('project_register') or {}
    otp_cfg = project_cfg.get('otp') or {}

    email = (sys.argv[1] if len(sys.argv) > 1 else '').strip()
    if not email:
        email = (project_cfg.get('target_email') or '').strip()
    if not email:
        print('用法: python project_register.py <邮箱>')
        print('或在 config.json → project_register.target_email 填写邮箱')
        return 1

    account = find_account(email)
    if not account:
        print(f'[OTP] - 在 {TOKEN_FILE} 中未找到: {email}')
        print('请确认该邮箱已完成 OAuth2，且写入了 outlook_token.txt')
        return 1

    print(f'[OTP] - 开始轮询 {account["email"]} …')
    print(f'[OTP] - lookback={otp_cfg.get("lookback_sec", 300)}s timeout={otp_cfg.get("timeout_sec", 120)}s')
    try:
        code = poll_otp(account, otp_cfg, started_at=None, verbose=True)
    except Exception as e:
        print(f'[OTP] - 失败: {e}')
        return 1

    print(f'[OTP] - 验证码: {code}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
