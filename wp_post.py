#!/usr/bin/env python3
from __future__ import annotations

import argparse
import configparser
import html
import json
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


def read_template(template_path: Path) -> str:
    with open(template_path, 'r', encoding='utf-8') as f:
        return f.read()


def normalize_title(title: str) -> str:
    """Normalize title text for series matching."""
    title = html.unescape(title)
    title = re.sub(r'<[^>]+>', '', title)
    normalized = title.replace('〜', '~').replace('～', '~')
    normalized = re.sub(r'\s+', ' ', normalized)
    return normalized.strip()


def extract_title_base_and_no(title: str) -> tuple[str, int | None]:
    """Extract base title and number from "Title ~ No" format."""
    normalized = normalize_title(title)
    match = re.match(r'^(.+?)\s*~\s*(\d+)$', normalized)
    if match:
        return match.group(1).strip(), int(match.group(2))
    return normalized, None


def find_latest_series_number(session: requests.Session, auth: HTTPBasicAuth, url: str, 
                              title_base: str, per_page: int = 100) -> int | None:
    """Fetch latest posts and find the maximum number in a series matching title_base."""
    endpoint = f'{url}/wp-json/wp/v2/posts'
    params = {'per_page': per_page, 'orderby': 'date', 'order': 'desc'}

    try:
        response = session.get(endpoint, auth=auth, params=params, timeout=30)
        response.raise_for_status()
    except Exception as exc:
        print(f'警告: 最新投稿の取得に失敗しました: {exc}', file=sys.stderr)
        return None

    posts = response.json()
    if not isinstance(posts, list):
        return None

    normalized_title_base = normalize_title(title_base)
    max_no = None
    for post in posts:
        post_title = post.get('title', {}).get('rendered', '') if isinstance(post.get('title'), dict) else post.get('title', '')
        base, no = extract_title_base_and_no(post_title)
        if base != normalized_title_base:
            continue

        if no is not None:
            if max_no is None or no > max_no:
                max_no = no
        else:
            # Exact title match without number counts as first in series
            if max_no is None or max_no < 1:
                max_no = 1

    return max_no


def find_latest_post_in_series(session: requests.Session, auth: HTTPBasicAuth, url: str,
                               title_base: str, target_no: int, per_page: int = 100) -> dict | None:
    """Fetch the previous post in a series (target_no - 1)."""
    endpoint = f'{url}/wp-json/wp/v2/posts'
    params = {'per_page': per_page, 'orderby': 'date', 'order': 'desc'}

    try:
        response = session.get(endpoint, auth=auth, params=params, timeout=30)
        response.raise_for_status()
    except Exception as exc:
        print(f'警告: 前回投稿の取得に失敗しました: {exc}', file=sys.stderr)
        return None

    posts = response.json()
    if not isinstance(posts, list):
        return None

    normalized_title_base = normalize_title(title_base)
    for post in posts:
        post_title = post.get('title', {}).get('rendered', '') if isinstance(post.get('title'), dict) else post.get('title', '')
        base, no = extract_title_base_and_no(post_title)
        if base != normalized_title_base:
            continue

        if target_no - 1 == 1 and no is None and normalize_title(post_title) == normalized_title_base:
            return post

        if no is not None and no == target_no - 1:
            return post

    return None


def update_template_prev_post(content: str, prev_post: dict | None) -> str:
    """Update template: remove prev post section if None, or insert link if available."""
    if not prev_post:
        # Remove the entire previous post section
        pattern = r'■前回のお話はこちら\s*\n\s*↓\s*\n\s*<blockquote>[^<]*</blockquote>'
        updated = re.sub(pattern, '', content, flags=re.MULTILINE)
        return updated

    prev_title = prev_post.get('title', {}).get('rendered', '') if isinstance(prev_post.get('title'), dict) else prev_post.get('title', '')
    prev_url = prev_post.get('link', '')

    if not prev_title or not prev_url:
        # No valid data, remove the section
        pattern = r'■前回のお話はこちら\s*\n\s*↓\s*\n\s*<blockquote>[^<]*</blockquote>'
        updated = re.sub(pattern, '', content, flags=re.MULTILINE)
        return updated

    # Replace <blockquote>title ~ No</blockquote> with the previous post link
    prev_link = f'<a href="{prev_url}">{prev_title}</a>'
    pattern = r'<blockquote>title ~ No</blockquote>'
    replacement = f'<blockquote>{prev_link}</blockquote>'
    updated = re.sub(pattern, replacement, content)

    return updated


def insert_uploaded_images(content: str, image_urls: list[str]) -> str:
    """Insert uploaded images after <h2>■本編</h2> tag."""
    if not image_urls:
        return content
    
    image_html = '\n'.join([f'<img src="{url}" alt="" style="max-width: 100%; height: auto;" />' for url in image_urls])
    pattern = r'(<h2>■本編</h2>)'
    replacement = r'\1\n' + image_html
    updated = re.sub(pattern, replacement, content)
    return updated


def load_uploaded_image_urls(uploaded_images_file: Path) -> list[str]:
    if not uploaded_images_file.exists():
        return []

    try:
        with open(uploaded_images_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as exc:
        print(f'警告: アップロード画像情報の読み込みに失敗しました: {exc}', file=sys.stderr)
        return []

    urls: list[str] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, str):
                urls.append(item)
            elif isinstance(item, dict) and item.get('url'):
                urls.append(item['url'])
    return [url for url in urls if url]


def find_attachment_id_by_url(session: requests.Session, auth: HTTPBasicAuth, url: str, image_url: str, per_page: int = 100) -> int | None:
    """Find a media attachment ID by exact source_url."""
    endpoint = f'{url}/wp-json/wp/v2/media'
    params = {'per_page': per_page}

    try:
        response = session.get(endpoint, auth=auth, params=params, timeout=30)
        response.raise_for_status()
    except Exception as exc:
        print(f'警告: メディア検索に失敗しました: {exc}', file=sys.stderr)
        return None

    attachments = response.json()
    if not isinstance(attachments, list):
        return None

    for item in attachments:
        src = item.get('source_url') or item.get('guid', {}).get('rendered', '')
        if src == image_url:
            return item.get('id')

    return None


def create_post(session: requests.Session, auth: HTTPBasicAuth, url: str, title: str, content: str, 
                status: str = 'draft', category_id: int | None = None, featured_media: int | None = None) -> requests.Response:
    endpoint = f'{url}/wp-json/wp/v2/posts'

    payload = {
        'title': title,
        'content': content,
        'status': status,
    }

    if category_id:
        payload['categories'] = [category_id]
    if featured_media is not None:
        payload['featured_media'] = featured_media

    response = session.post(endpoint, auth=auth, json=payload, timeout=30)
    return response


def main() -> int:
    base_dir = Path(__file__).resolve().parent
    cfg_path = base_dir / 'wp_config.ini'
    template_path = base_dir / 'template.html'

    if not cfg_path.exists():
        print('設定ファイルが見つかりません:', cfg_path, file=sys.stderr)
        return 1

    if not template_path.exists():
        print('テンプレートファイルが見つかりません:', template_path, file=sys.stderr)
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

    parser = argparse.ArgumentParser(description='WordPress に投稿を追加します。')
    parser.add_argument('title', help='投稿のタイトル（"Title ~ No" 形式またはタイトルのみ。Noは自動計算可能）')
    parser.add_argument('--status', default='draft', choices=['draft', 'publish', 'pending', 'future'],
                        help='投稿ステータス（デフォルト: draft）')
    parser.add_argument('--category', type=int, help='カテゴリID（オプション）')
    parser.add_argument('--template', type=str, default=str(template_path), 
                        help=f'テンプレートファイルパス（デフォルト: {template_path}）')
    parser.add_argument('--no', type=int, help='連番を明示的に指定（省略時は自動取得）')
    args = parser.parse_args()

    template_file = Path(args.template)
    if not template_file.exists():
        print('テンプレートファイルが見つかりません:', template_file, file=sys.stderr)
        return 4

    try:
        content = read_template(template_file)
    except Exception as exc:
        print('テンプレートファイルの読み込みに失敗しました:', exc, file=sys.stderr)
        return 5

    # Parse title and determine series number
    title_base, title_no = extract_title_base_and_no(args.title)
    title_base = normalize_title(title_base)

    auth = HTTPBasicAuth(username, password)
    session = requests.Session()
    session.headers.update({'User-Agent': 'WP Post Script (python)'})

    # Determine final number
    final_no = None
    if args.no is not None:
        final_no = args.no
    elif title_no is not None:
        final_no = title_no
    else:
        # Try to auto-detect next number from latest posts
        latest_no = find_latest_series_number(session, auth, url, title_base)
        if latest_no is not None:
            final_no = latest_no + 1
        else:
            final_no = 1

    # Build final title
    if final_no is not None:
        final_title = f'{title_base} ~ {final_no}'
    else:
        final_title = title_base

    # Try to find previous post (if any) and update content accordingly
    prev_post = None
    if final_no is not None and final_no > 1:
        prev_post = find_latest_post_in_series(session, auth, url, title_base, final_no)

    # Always apply template update: if prev_post is None the section will be removed
    content = update_template_prev_post(content, prev_post)

    # Load and insert uploaded images
    uploaded_images_file = base_dir / 'uploaded_images.json'
    image_urls = load_uploaded_image_urls(uploaded_images_file)

    if image_urls:
        content = insert_uploaded_images(content, image_urls)
        print(f'{len(image_urls)} 個の画像を挿入しました。')
    else:
        print('警告: uploaded_images.json に画像 URL がありません。wp_upload.py を先に実行してください。', file=sys.stderr)

    # Try to resolve the first image to an attachment ID for featured_media
    featured_media_id = None
    if image_urls:
        first_url = image_urls[0]
        try:
            featured_media_id = find_attachment_id_by_url(session, auth, url, first_url)
            if featured_media_id is None:
                print('警告: 最初の画像のメディアIDが見つかりませんでした。サムネイルは設定されません。', file=sys.stderr)
            else:
                print(f'サムネイルに設定するメディアID={featured_media_id}')
        except Exception as exc:
            print(f'警告: メディアID取得中にエラーが発生しました: {exc}', file=sys.stderr)

    print(f'投稿作成中: タイトル="{final_title}", ステータス={args.status}')
    response = create_post(session, auth, url, final_title, content, args.status, args.category, featured_media=featured_media_id)

    if response.status_code in (200, 201):
        json_data = response.json()
        post_id = json_data.get('id')
        post_url = json_data.get('link', '')
        print(f'投稿作成成功: ID={post_id}, タイトル="{final_title}", URL={post_url}')

        # 投稿内容はテンプレートを加工して生成済みです。template.html 自体は変更しません。
        print('投稿内容はテンプレートを加工して送信しました（template.html は変更していません）。')

        if prev_post:
            prev_title = prev_post.get('title', {}).get('rendered', '') if isinstance(prev_post.get('title'), dict) else prev_post.get('title', '')
            print(f'前回投稿をリンク: {prev_title}')
        
        return 0
    elif response.status_code == 401:
        print(f'認証エラー: HTTP {response.status_code}', file=sys.stderr)
        print('アプリケーションパスワードか Basic Auth 認証情報を確認してください。', file=sys.stderr)
        print(response.text, file=sys.stderr)
        return 6
    else:
        print(f'投稿作成失敗: HTTP {response.status_code}', file=sys.stderr)
        print(response.text, file=sys.stderr)
        return 7


if __name__ == '__main__':
    try:
        import requests  # noqa: F401
    except Exception:
        print('requests パッケージが必要です。python3 -m pip install --user requests を実行してください。', file=sys.stderr)
        sys.exit(10)
    sys.exit(main())
