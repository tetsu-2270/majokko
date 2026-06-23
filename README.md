WP admin login tester

Usage:

1. Edit `wp_config.ini` in this directory and set `url`, `username`, `password`.
2. Run the script:

```bash
cd scripts/majokko
php wp_login.php
```

Python (alternative):

1. Install dependency:

```bash
python3 -m pip install --user requests
```

2. Run the Python tester:

```bash
cd scripts/majokko
python3 wp_login.py
```

Upload images from `image/`:

```bash
cd scripts/majokko
python3 wp_upload.py
```

Upload specific files:

```bash
python3 wp_upload.py IMG_4253.JPG IMG_4254.JPG
```

Create post from template:

```bash
python3 wp_post.py "話題"
```

This will auto-detect the latest number and create "話題 ~ 6" (if the latest is "話題 ~ 5").
It also updates the "■前回のお話はこちら" section in template.html to link the previous post.

Create post with explicit number:

```bash
python3 wp_post.py "話題 ~ 10"
```

or

```bash
python3 wp_post.py "話題" --no 10
```

Create post and publish immediately:

```bash
python3 wp_post.py "話題" --status publish
```

Create post with category:

```bash
python3 wp_post.py "話題" --category 5
```

Authentication method:
- This script uses Basic Auth / WordPress Application Password style credentials via REST API.
- Set `app_password` in `wp_config.ini` if your normal account password is not accepted.

Example wp_config.ini:

```ini
url = "https://majokko33.nbblog.jp"
username = "majokko.33"
app_password = "abcd efgh ijkl mnop"
```

The login script checks `wp-login.php` and `wp-admin/edit.php`. The upload script uses WordPress REST API to post media files from the `image/` directory.
