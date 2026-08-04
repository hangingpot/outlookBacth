"""
项目注册入口：用 Outlook Token 邮箱自动注册目标项目。

用法:
  python project_register.py
  python project_register.py --otp <邮箱>     # 只拉验证码
  python project_register.py --otp            # 用 config.project_register.target_email
"""
import os
import sys
import time
import json
from concurrent.futures import ThreadPoolExecutor

from mailbox_pool import MailboxPool, TOKEN_FILE, find_account_by_email
from email_otp import poll_otp
from controllers.patchright_controller import PatchrightController
from controllers.playwright_controller import PlaywrightController
from controllers.project_register_flow import ProjectRegisterFlow


def load_config():
    with open('config.json', 'r', encoding='utf-8') as f:
        return json.load(f)


def process_single_flow(controller, account, project_cfg):
    page = None
    try:
        page = controller.get_thread_page()
        flow = ProjectRegisterFlow(controller, project_cfg)
        return flow.run(page, account)
    except Exception as e:
        print(f'[ProjectRegister: Error] - {account.get("email")}: {e}')
        return False
    finally:
        controller.clean_up(page, 'done_browser')


def run_concurrent_flows(controller, pool, project_cfg, concurrent_flows=1, max_tasks=1):
    task_counter = 0
    succeeded = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=concurrent_flows) as executor:
        running = set()
        while task_counter < max_tasks or running:
            done = {f for f in running if f.done()}
            for future in done:
                try:
                    if future.result():
                        succeeded += 1
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    print(e)
                running.remove(future)

            while len(running) < concurrent_flows and task_counter < max_tasks:
                account = pool.acquire()
                if not account:
                    break
                running.add(executor.submit(process_single_flow, controller, account, project_cfg))
                task_counter += 1

            if task_counter >= max_tasks and not running:
                break
            if not running and pool.remaining() <= 0:
                break
            time.sleep(0.5)

    print(f'\n[ProjectRegister: Result] - 共提交: {task_counter}, 成功 {succeeded}, 失败 {failed}')


def run_otp_only(project_cfg, email=''):
    """只拉取某邮箱验证码（不跑注册流程）。"""
    otp_cfg = project_cfg.get('otp') or {}
    email = (email or project_cfg.get('target_email') or '').strip()
    if not email:
        print('用法: python project_register.py --otp <邮箱>')
        print('或在 config.json → project_register.target_email 填写邮箱')
        return 1

    account = find_account_by_email(email)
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


def run_register(data, project_cfg):
    home_url = (project_cfg.get('home_url') or project_cfg.get('register_url') or '').strip()
    if not home_url:
        print('[ProjectRegister: Error] - 请在 config.json 的 project_register.home_url 填写官网入口（如 https://cursor.com/）')
        return 1

    os.makedirs('Results', exist_ok=True)

    pool = MailboxPool()
    if pool.remaining() <= 0:
        token_lines = 0
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
                token_lines = sum(1 for line in f if line.strip())
        skipped = pool.skipped()
        print('[ProjectRegister: Error] - 无可用邮箱。')
        print(f'  outlook_token.txt 行数: {token_lines}')
        print(f'  已成功注册跳过: {len(skipped)} -> {skipped}')
        print('  说明: 只有写入 Results/project_registered.txt 的邮箱会被跳过；失败可重试。')
        print('  若 token 文件为空，请先 python password_to_token.py 或 python main.py')
        return 1

    print(f'[ProjectRegister] - 可用邮箱 {pool.remaining()}，已成功跳过 {len(pool.skipped())}')

    max_tasks = int(project_cfg.get('max_tasks') or data.get('max_tasks') or 1)
    concurrent_flows = int(project_cfg.get('concurrent_flows') or data.get('concurrent_flows') or 1)
    max_tasks = min(max_tasks, pool.remaining())

    choose = data.get('choose_browser')
    if choose == 'patchright':
        controller = PatchrightController()
    elif choose == 'playwright':
        controller = PlaywrightController()
    else:
        print('不支持的浏览器类型，填写 patchright 或者 playwright')
        return 1

    print(f'[ProjectRegister] - home={home_url}, tasks={max_tasks}, available_mailboxes={pool.remaining()}')
    try:
        run_concurrent_flows(controller, pool, project_cfg, concurrent_flows, max_tasks)
    finally:
        controller.clean_up(type='all_browser')
    return 0


def main():
    data = load_config()
    project_cfg = data.get('project_register') or {}

    args = sys.argv[1:]
    if args and args[0] in ('--otp', 'otp'):
        email = args[1] if len(args) > 1 else ''
        return run_otp_only(project_cfg, email)

    return run_register(data, project_cfg)


if __name__ == '__main__':
    raise SystemExit(main())
