import re
import time
from datetime import datetime, timezone
import requests
from get_token import get_proxy, refresh_access_token


GRAPH_MESSAGES_URL = 'https://graph.microsoft.com/v1.0/me/messages'


def ensure_access_token(account, skew_sec=120):
    """确保 account 持有可用 access_token，必要时刷新并回写 account 字段。"""
    now = datetime.now().timestamp()
    access = account.get('access_token') or ''
    expire_at = float(account.get('expire_at') or 0)
    if access and expire_at > now + skew_sec:
        return access

    access, expire_at = refresh_access_token(account['refresh_token'])
    if not access:
        print('[ProjectRegister: OTP] - refresh token 失败，请重新完成 OAuth2')
        return None
    account['access_token'] = access
    account['expire_at'] = expire_at
    return access


def _message_text(message):
    subject = message.get('subject') or ''
    body = message.get('body') or {}
    content = body.get('content') or ''
    content = re.sub(r'<[^>]+>', ' ', content)
    from_addr = ''
    try:
        from_addr = (((message.get('from') or {}).get('emailAddress') or {}).get('address') or '')
    except Exception:
        from_addr = ''
    return subject, content, from_addr.lower()


def _match_keywords(text, keywords):
    if not keywords:
        return True
    lower = (text or '').lower()
    return any(k.lower() in lower for k in keywords if k)


def extract_otp(text, pattern):
    match = re.search(pattern, text or '', re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    if match.lastindex:
        return match.group(1)
    return match.group(0)


def _as_utc(dt):
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fetch_recent_messages(access_token, top=15):
    headers = {'Authorization': f'Bearer {access_token}'}
    params = {
        '$top': str(top),
        '$orderby': 'receivedDateTime desc',
        '$select': 'subject,body,from,receivedDateTime',
    }
    response = requests.get(
        GRAPH_MESSAGES_URL,
        headers=headers,
        params=params,
        proxies=get_proxy(),
        timeout=30,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Graph 拉信失败 HTTP {response.status_code}: {response.text[:200]}")
    return response.json().get('value') or []


def poll_otp(account, otp_config, started_at=None, verbose=False):
    """
    轮询邮箱提取验证码。
    成功返回验证码字符串；失败抛出 RuntimeError（超时 / token / 提取失败）。

    started_at:
      - 传入时：只接受该时刻前后附近的新邮件（注册流程用）
      - None：只按 lookback_sec 回看，适合手动拉已有验证码
    """
    pattern = otp_config.get('body_regex') or r'\b(\d{6})\b'
    poll_interval = float(otp_config.get('poll_interval_sec') or 3)
    timeout_sec = float(otp_config.get('timeout_sec') or 120)
    lookback_sec = float(otp_config.get('lookback_sec') or 300)
    subject_keywords = otp_config.get('subject_keywords') or []
    from_keywords = otp_config.get('from_keywords') or []

    filter_by_start = started_at is not None
    if started_at is None:
        started_at = datetime.now(timezone.utc)
    started_at = _as_utc(started_at)
    deadline = time.time() + timeout_sec
    last_error = None
    round_idx = 0

    while time.time() < deadline:
        round_idx += 1
        remaining = int(deadline - time.time())
        access = ensure_access_token(account)
        if not access:
            raise RuntimeError('无法获得有效 access token，请重新完成 OAuth2')

        try:
            if verbose:
                print(f'[OTP] - 第 {round_idx} 轮拉信，剩余约 {remaining}s …')
            messages = fetch_recent_messages(access)
            if verbose:
                print(f'[OTP] - 拉到最近邮件 {len(messages)} 封')

            for message in messages:
                received_raw = message.get('receivedDateTime')
                subject, body, from_addr = _message_text(message)
                received = None
                if received_raw:
                    try:
                        received = _as_utc(datetime.fromisoformat(received_raw.replace('Z', '+00:00')))
                        age = (datetime.now(timezone.utc) - received).total_seconds()
                        if age > lookback_sec:
                            if verbose and round_idx == 1:
                                print(
                                    f'[OTP] - 跳过(过旧 {int(age)}s): from={from_addr or "-"} '
                                    f'subject={subject[:80]!r}'
                                )
                            continue
                        # 注册流程：忽略明显早于点击验证码前的旧信
                        if filter_by_start and (started_at - received).total_seconds() > 30:
                            if verbose and round_idx == 1:
                                print(f'[OTP] - 跳过(早于 started_at): subject={subject[:80]!r}')
                            continue
                    except Exception:
                        pass

                if verbose:
                    print(
                        f'[OTP] - 候选: from={from_addr or "-"} '
                        f'received={received_raw or "-"} subject={subject[:80]!r}'
                    )
                if not _match_keywords(subject, subject_keywords):
                    if verbose:
                        print('[OTP] - 主题关键词不匹配，跳过')
                    continue
                if from_keywords and not any(k.lower() in from_addr for k in from_keywords if k):
                    if verbose:
                        print('[OTP] - 发件人不匹配，跳过')
                    continue

                code = extract_otp(f"{subject}\n{body}", pattern)
                if code:
                    return code
                last_error = '匹配到候选邮件但无法提取验证码'
                if verbose:
                    preview = re.sub(r'\s+', ' ', body or '')[:120]
                    print(f'[OTP] - 未匹配验证码正则，正文预览: {preview!r}')
        except Exception as e:
            last_error = str(e)
            print(f"[OTP] - 拉信异常: {e}")

        if verbose and round_idx == 1:
            print('[OTP] - 回看窗口内暂无验证码，继续等待新邮件…')
        time.sleep(poll_interval)

    raise RuntimeError(last_error or '验证码超时')
