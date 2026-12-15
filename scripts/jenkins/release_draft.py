"""Create/update only a GitHub draft for the verified source revision."""
import json
import os

from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ci import ROOT, digest, verify

REPO = 'Soily/SeventhSunEngineDJAutoSync'
API = f'https://api.github.com/repos/{REPO}'
UPLOAD = f'https://uploads.github.com/repos/{REPO}'


def request(method, url, payload=None, *, file=None, missing_ok=False):
    headers = {'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
               'Accept': 'application/vnd.github+json',
               'X-GitHub-Api-Version': '2022-11-28',
               'User-Agent': 'SeventhSunEngineDJAutoSync-Jenkins'}
    if file is not None:
        headers['Content-Type'] = 'application/octet-stream'
        headers['Content-Length'] = str(file.stat().st_size)
        with file.open('rb') as stream:
            return send(Request(url, data=stream, headers=headers, method=method), missing_ok)
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode('utf-8')
    return send(Request(url, data=data, headers=headers, method=method), missing_ok)


def send(req, missing_ok):
    try:
        with urlopen(req, timeout=600) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except HTTPError as error:
        if missing_ok and error.code == 404:
            return None
        # Never print request headers / credentials.
        raise RuntimeError(f'GitHub {req.method} failed: HTTP {error.code}: '
                           + error.read().decode('utf-8', errors='replace')) from None


def pages(url):
    for page in range(1, 10001):
        sep = '&' if '?' in url else '?'
        entries = request('GET', f'{url}{sep}per_page=100&page={page}')
        yield from entries
        if len(entries) < 100:
            return
    raise RuntimeError('GitHub pagination limit reached')


def tag_commit(tag):
    ref = request('GET', API + '/git/ref/tags/' + quote(tag, safe=''), missing_ok=True)
    if ref is None:
        return None
    obj = ref['object']
    while obj['type'] == 'tag':
        obj = request('GET', API + '/git/tags/' + obj['sha'])['object']
    if obj['type'] != 'commit':
        raise ValueError(f'Tag {tag} does not identify a commit')
    return obj['sha']


def publish(record):
    tag = 'v' + record['version']
    commit = record['commit']
    actual = tag_commit(tag)
    if actual is not None and actual != commit:
        raise ValueError(f'Existing {tag} points to {actual}, not {commit}')
    matches = [r for r in pages(API + '/releases') if r['tag_name'] == tag]
    if len(matches) > 1:
        raise ValueError(f'Ambiguous releases for {tag}')
    if matches:
        release = matches[0]
        if not release['draft']:
            raise ValueError(f'{tag} is already published; no assets changed')
        if actual is None and release['target_commitish'] != commit:
            raise ValueError(f'Draft {tag} targets another revision; no assets changed')
    else:
        notes = (ROOT / 'ReleaseNotes' / f'{tag}.md').read_text(encoding='utf-8')
        release = request('POST', API + '/releases', dict(tag_name=tag,
                          target_commitish=commit, name=tag, body=notes,
                          draft=True, prerelease=False))
    rid = release['id']
    for name, sha in record['artifacts'].items():
        path = ROOT / 'dist' / name
        # Recheck on each iteration: never intentionally update a published release.
        current = request('GET', API + f'/releases/{rid}')
        if not current['draft']:
            raise ValueError(f'{tag} is no longer a draft')
        if digest(path) != sha:
            raise ValueError(f'Artifact changed after verification: {name}')
        assets = [a for a in pages(API + f'/releases/{rid}/assets') if a['name'] == name]
        if len(assets) > 1:
            raise ValueError(f'Ambiguous asset: {name}')
        if assets:
            asset = assets[0]
            if asset.get('state') == 'uploaded' and asset.get('digest') == 'sha256:' + sha:
                print(f'Already uploaded: {name}', flush=True)
                continue
            # Only replace an asset on the same-revision draft, never on a public release.
            request('DELETE', API + f'/releases/assets/{asset["id"]}')
        uploaded = request('POST', UPLOAD + f'/releases/{rid}/assets?' + urlencode({'name': name}), file=path)
        if uploaded['state'] != 'uploaded' or uploaded['size'] != path.stat().st_size:
            raise ValueError(f'Incomplete upload: {name}')
        if uploaded.get('digest') and uploaded['digest'] != 'sha256:' + sha:
            raise ValueError(f'GitHub checksum mismatch: {name}')
        print(f'Uploaded: {name}', flush=True)
    print(f'Draft ready: {release["html_url"]}', flush=True)


def main():
    record = json.loads((ROOT / 'ci-release.json').read_text(encoding='utf-8'))
    if record['mode'] != 'Release':
        raise ValueError('Development builds do not create GitHub drafts')
    if verify('Release', record['commit']) != record:
        raise ValueError('Verified release metadata changed')
    publish(record)


if __name__ == '__main__':
    main()
