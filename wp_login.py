#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import requests
import configparser


def read_config(path: str) -> dict:
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    if not content.lstrip().startswith('['):
        content = '[wp]\n' + content
    cfg = configparser.ConfigParser()
    cfg.read_string(content)
    section = cfg['wp']
    return {k: v.strip().strip('"').strip("'") for k, v in section.items()}


def main() -> int:
    cfg_path = os.path.join(os.path.dirname(__file__), 'wp_config.ini')
    if not os.path.exists(cfg_path):
        print('設定ファイルが見つかりません:', cfg_path, file=sys.stderr)
        return 1

    cfg = read_config(cfg_path)
    url = cfg.get('url', '').rstrip('/')
    username = cfg.get('username', '')
    password = cfg.get('password', '')

    if not url or not username:
        print("wp_config.ini に 'url' と 'username' を設定してください", file=sys.stderr)
        return 2

    login_url = f"{url}/wp-login.php"
    admin_check = f"{url}/wp-admin/edit.php"

    session = requests.Session()
    session.headers.update({'User-Agent': 'WP Login Script (python)'})

    payload = {
        'log': username,
        'pwd': password,
        'wp-submit': 'Log In',
        'redirect_to': f"{url}/wp-admin/",
        'testcookie': '1',
    }

    try:
        r = session.post(login_url, data=payload, allow_redirects=True, timeout=15)
    except requests.RequestException as exc:
        print('ログイン時に接続エラー:', exc, file=sys.stderr)
        return 3

    try:
        r2 = session.get(admin_check, allow_redirects=True, timeout=15)
    except requests.RequestException as exc:
        print('管理ページ確認時に接続エラー:', exc, file=sys.stderr)
        return 4

    effective_url = r2.url
    code = r2.status_code

    if code == 200 and 'wp-login.php' not in effective_url:
        print(f'ログイン成功: 管理画面にアクセスできました。URL: {effective_url}')
        return 0
    else:
        print(f'ログイン失敗または管理ページにアクセスできません。HTTPコード: {code} URL: {effective_url}', file=sys.stderr)
        return 5


if __name__ == '__main__':
    try:
        import requests  # noqa: F401
    except Exception:  # pragma: no cover
        print('requests パッケージが必要です。pip install requests を実行してください。', file=sys.stderr)
        sys.exit(10)
    sys.exit(main())
