"""Historical lesson module retained as a compatibility wrapper."""
from urllib.parse import urlparse, parse_qs
import re


def extract_video_id(url: str):
    try:
        p = urlparse(url)
    except ValueError:
        return None
    try:
        valid_port = p.port in (None, 80, 443)
    except ValueError:
        return None
    if p.scheme not in ('https', 'http') or not valid_port:
        return None
    host = (p.hostname or '').lower()
    if host in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'):
        if p.path == '/watch':
            candidate = parse_qs(p.query).get('v', [''])[0]
        elif p.path.startswith(('/shorts/', '/live/', '/embed/')):
            candidate = p.path.split('/')[2]
        else:
            return None
    elif host in ('youtu.be', 'www.youtu.be'):
        candidate = p.path.strip('/').split('/')[0]
    else:
        return None
    return candidate if re.fullmatch(r'[A-Za-z0-9_-]{11}', candidate or '') else None


if __name__ == '__main__':
    print(extract_video_id('https://youtube.com/shorts/OAZpSsu03VA'))
