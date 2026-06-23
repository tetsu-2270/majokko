#!/usr/bin/env python3
from __future__ import annotations

import argparse
import configparser
import json
import mimetypes
import os
import re
import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth


def read_config(path: str) -> dict:
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    if not content.lstrip().startswith('['):
        content = '[wp]\n' + content
    cfg = configparser.ConfigParser()
    cfg.read_string(content)
    section = cfg['wp']
    return {k: v.strip().strip('"').strip("'") for k, v in section.items()}


def create_login_session(url: str, username: str, password: str) -> requests.Session:
    session = requests.Session()
    session.headers.update({'User-Agent': 'WP Upload Script (python)'})

    login_url = f'{url}/wp-login.php'
    payload = {
        'log': username,
        'pwd': password,
        'wp-submit': 'Log In',
        'redirect_to': f'{url}/wp-admin/',
        'testcookie': '1',
    }

    response = session.post(login_url, data=payload, allow_redirects=True, timeout=15)
    if response.status_code >= 400:
        raise RuntimeError(f'ログインリクエストが失敗しました。HTTP {response.status_code}')

    if 'wp-login.php' in response.url or 'login' in response.url.lower():
        raise RuntimeError('ログインに失敗しました。認証情報を確認してください。')

    return session


def upload_image_basic(session: requests.Session, auth: HTTPBasicAuth, url: str, image_path: Path, metadata: dict) -> requests.Response:
    endpoint = f'{url}/wp-json/wp/v2/media'
    filename = image_path.name

    mime_type, _ = mimetypes.guess_type(str(image_path))
    if not mime_type:
        mime_type = 'application/octet-stream'

    headers = {
        'User-Agent': 'WP Upload Script (python)',
        'Content-Disposition': f'attachment; filename="{filename}"',
    }

    data = {}
    if metadata.get('title'):
        data['title'] = metadata['title']
    if metadata.get('alt_text'):
        data['alt_text'] = metadata['alt_text']
    if metadata.get('caption'):
        data['caption'] = metadata['caption']
    if metadata.get('description'):
        data['description'] = metadata['description']

    with open(image_path, 'rb') as f:
        files = {'file': (filename, f, mime_type)}
        response = session.post(endpoint, auth=auth, headers=headers, files=files, data=data, timeout=30)

    return response


def fetch_wp_nonce(session: requests.Session, url: str) -> str:
    admin_url = f'{url}/wp-admin/'
    response = session.get(admin_url, allow_redirects=True, timeout=15)
    response.raise_for_status()

    match = re.search(r'"nonce"\s*:\s*"([^"\\]+)"', response.text)
    if not match:
        raise RuntimeError('管理ページから WP REST API nonce を取得できませんでした。')
    return match.group(1)


def upload_image(session: requests.Session, url: str, nonce: str, image_path: Path, metadata: dict) -> requests.Response:
    endpoint = f'{url}/wp-json/wp/v2/media'
    filename = image_path.name

    mime_type, _ = mimetypes.guess_type(str(image_path))
    if not mime_type:
        mime_type = 'application/octet-stream'

    headers = {
        'X-WP-Nonce': nonce,
        'Content-Disposition': f'attachment; filename="{filename}"',
    }

    data = {}
    if metadata.get('title'):
        data['title'] = metadata['title']
    if metadata.get('alt_text'):
        data['alt_text'] = metadata['alt_text']
    if metadata.get('caption'):
        data['caption'] = metadata['caption']
    if metadata.get('description'):
        data['description'] = metadata['description']

    with open(image_path, 'rb') as f:
        files = {'file': (filename, f, mime_type)}
        response = session.post(endpoint, headers=headers, files=files, data=data, timeout=30)

    return response


def get_image_paths(image_dir: Path, filenames: list[str] | None) -> list[Path]:
    if filenames:
        paths: list[Path] = []
        for name in filenames:
            candidate = Path(name)
            if not candidate.is_absolute():
                candidate = image_dir / name
            if not candidate.exists() or not candidate.is_file():
                raise FileNotFoundError(f'画像ファイルが見つかりません: {candidate}')
            paths.append(candidate)
        return paths

    entries = [p for p in sorted(image_dir.iterdir()) if p.is_file() and not p.name.startswith('.')]
    if not entries:
        raise FileNotFoundError(f'画像ディレクトリにファイルが存在しません: {image_dir}')
    return entries


def main() -> int:
    base_dir = Path(__file__).resolve().parent
    cfg_path = base_dir / 'wp_config.ini'
    image_dir = base_dir / 'image'

    if not cfg_path.exists():
        print('設定ファイルが見つかりません:', cfg_path, file=sys.stderr)
        return 1

    if not image_dir.exists():
        print('画像ディレクトリが見つかりません:', image_dir, file=sys.stderr)
        return 2

    cfg = read_config(str(cfg_path))
    url = cfg.get('url', '').rstrip('/')
    username = cfg.get('username', '')
    password = cfg.get('app_password', '') or cfg.get('password', '')

    if not url or not username:
        print("wp_config.ini に 'url' と 'username' を設定してください", file=sys.stderr)
        return 3

    if not password:
        print("wp_config.ini に 'app_password' または 'password' を設定してください", file=sys.stderr)
        return 3

    parser = argparse.ArgumentParser(description='WordPress REST API で画像をアップロードします。')
    parser.add_argument('files', nargs='*', help='image/ 配下の画像ファイル名。指定がない場合は全ファイルをアップロードします。')
    parser.add_argument('--title', help='アップロード時のタイトル')
    parser.add_argument('--alt', help='代替テキスト')
    parser.add_argument('--caption', help='キャプション')
    parser.add_argument('--description', help='説明')
    args = parser.parse_args()

    try:
        paths = get_image_paths(image_dir, args.files if args.files else None)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 4

    metadata = {
        'title': args.title,
        'alt_text': args.alt,
        'caption': args.caption,
        'description': args.description,
    }

    auth = HTTPBasicAuth(username, password)
    session = requests.Session()
    session.headers.update({'User-Agent': 'WP Upload Script (python)'})

    # Load or initialize uploaded_images.json
    uploaded_images_file = base_dir / 'uploaded_images.json'
    if uploaded_images_file.exists():
        with open(uploaded_images_file, 'r', encoding='utf-8') as f:
            previous_data = json.load(f)
    else:
        previous_data = []

    uploaded_image_urls: list[str] = []
    if isinstance(previous_data, list):
        for item in previous_data:
            if isinstance(item, str) and item:
                uploaded_image_urls.append(item)
            elif isinstance(item, dict) and item.get('url'):
                uploaded_image_urls.append(item['url'])

    success = 0
    for image_path in paths:
        print(f'アップロード中: {image_path.name}')
        response = upload_image_basic(session, auth, url, image_path, metadata)
        if response.status_code in (200, 201):
            json_data = response.json()
            image_url = json_data.get('source_url', json_data.get('guid', {}).get('rendered', ''))
            print('アップロード成功:', image_url)
            if image_url:
                uploaded_image_urls.append(image_url)
            else:
                print('警告: 画像URLが返されませんでした。', file=sys.stderr)
            success += 1
        elif response.status_code == 401:
            print(f'アップロード失敗: {image_path.name} HTTP {response.status_code}', file=sys.stderr)
            print('認証エラーです。アプリケーションパスワードか Basic Auth が必要です。', file=sys.stderr)
            print(response.text, file=sys.stderr)
            break
        else:
            print(f'アップロード失敗: {image_path.name} HTTP {response.status_code}', file=sys.stderr)
            print(response.text, file=sys.stderr)

    # Save uploaded image URLs for wp_post.py to use
    if uploaded_image_urls:
        with open(uploaded_images_file, 'w', encoding='utf-8') as f:
            json.dump(uploaded_image_urls, f, ensure_ascii=False, indent=2)
        print(f'アップロード情報を保存: {uploaded_images_file}')

    print(f'完了: {success}/{len(paths)} 件のアップロードに成功しました。')
    return 0 if success == len(paths) else 6


if __name__ == '__main__':
    try:
        import requests  # noqa: F401
    except Exception:
        print('requests パッケージが必要です。python3 -m pip install --user requests を実行してください。', file=sys.stderr)
        sys.exit(10)
    sys.exit(main())
