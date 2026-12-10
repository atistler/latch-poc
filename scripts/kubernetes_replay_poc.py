#!/usr/bin/env python3
"""Browser acceptance for retained recordings from kubernetes_tty_poc.py.

Requires the optional Playwright package and an installed Chrome browser. This
logs into the disposable fixture as admin; it never exports browser credentials.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit


# Observe the actual DOM renderer, without accessing or replacing player state.
GEOMETRY = """() => {
    const screen = document.querySelector('.xterm-screen');
    const rows = screen?.querySelector('.xterm-rows');
    const measure = screen?.querySelector('.xterm-char-measure-element');
    if (!rows || !measure || !measure.textContent.length) return null;
    const cellWidth = measure.getBoundingClientRect().width / measure.textContent.length;
    return {rows: rows.children.length,
            cols: Math.round(screen.getBoundingClientRect().width / cellWidth),
            width: screen.getBoundingClientRect().width,
            height: screen.getBoundingClientRect().height,
            fontSize: getComputedStyle(rows).fontSize};
}"""


def fixture_file(args, name):
    path = str(Path(args.state) / 'warpgate' / name)
    if args.lima:
        return subprocess.run(['limactl', 'shell', args.lima, '--', 'sudo', 'cat', path],
                              check=True, capture_output=True).stdout
    return Path(path).read_bytes()


def certificate_pin(certificate):
    public_key = subprocess.run(['openssl', 'x509', '-pubkey', '-noout'],
                                input=certificate, check=True, capture_output=True).stdout
    der = subprocess.run(['openssl', 'pkey', '-pubin', '-outform', 'DER'],
                         input=public_key, check=True, capture_output=True).stdout
    return base64.b64encode(hashlib.sha256(der).digest()).decode()


def fetch(page, path, as_json=True):
    # Use Chromium's pinned TLS connection and in-memory login, not an API client
    # with different certificate settings. Do not log headers or browser storage.
    result = page.evaluate('''async path => {
        const response = await fetch('/@warpgate/admin/api/' + path);
        return {status: response.status, text: await response.text()};
    }''', path)
    if result['status'] != 200:
        raise RuntimeError(f"Fixture API {path} returned {result['status']}")
    return json.loads(result['text']) if as_json else result['text']


def seek(page, percent):
    # Drive the actual range input's event handler. Subsecond resize events need
    # more precision than clicking a pixel on the slider provides.
    page.locator('.toolbar input[type=range]').evaluate('''(input, percent) => {
        input.value = String(percent);
        input.dispatchEvent(new Event('input', {bubbles: true}));
    }''', percent)


def wait_size(page, rows, cols):
    page.wait_for_function(f'''expected => {{
        const size = ({GEOMETRY})();
        return size?.rows === expected[0] && size?.cols === expected[1];
    }}''', arg=[rows, cols])
    return page.evaluate(GEOMETRY)


def validate(args, evidence, result):
    from playwright.sync_api import sync_playwright, expect

    output = Path(args.output)
    grants = {grant['grant_id']: grant for grant in evidence['grants']}

    def check(name, condition):
        result['checks'].append({'name': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)

    pin = certificate_pin(fixture_file(args, 'tls.certificate.pem'))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel, headless=True,
            args=['--ignore-certificate-errors-spki-list=' + pin])
        result['versions'] = {'browser': browser.version,
                              'playwright': importlib.metadata.version('playwright')}
        context = browser.new_context(viewport={'width': 1440, 'height': 1100})
        page = context.new_page()
        errors = []
        responses = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('response', lambda response: responses.append({
            'path': urlsplit(response.url).path, 'status': response.status})
            if '/api/recordings/' in response.url else None)
        try:
            page.goto(args.url + '/')
            page.locator('input[name=username]').fill('admin')
            page.locator('input[name=password]').fill(
                fixture_file(args, 'admin-password').decode().strip())
            page.get_by_role('button', name='Log in', exact=True).click()
            page.get_by_role('link', name='Admin', exact=True).wait_for()
            check('fixture UI identifies Warpgate v0.31.1',
                  'v0.31.1' in page.locator('body').inner_text())
            for stream in evidence['streams']:
                operation, reason = stream['operation'], stream['reason']
                label = f'{operation}-{reason}'
                grant = grants[stream['grant_id']]
                recording = stream['recordings'][0]
                recording_id = recording['id']
                case = {'case': label, 'grant_id': grant['grant_id'],
                        'actor': grant['actor'], 'username': grant['username'],
                        'recording_id': recording_id, 'screenshots': [], 'seeks': []}
                result['recordings'].append(case)

                # Find the outer session containing this terminal recording.
                for session_id in stream['sessions']:
                    recordings = fetch(page, f'sessions/{session_id}/recordings')
                    if any(item['id'] == recording_id for item in recordings):
                        break
                else:
                    raise AssertionError(label + ': recording missing from sessions')
                session = fetch(page, f'sessions/{session_id}')
                case['session_id'] = session_id
                check(label + ': retained session identity',
                      session['username'] == grant['username'] == stream['username']
                      and session['protocol'] == 'Kubernetes' and bool(session['ended']))
                check(label + ': retained target identity', any(
                    item['target']['name'] == grant['username']
                    for item in session['target_sessions']))

                page.goto(args.url + '/@warpgate/admin#/status/sessions/' + session_id)
                page.get_by_role('heading', name='Kubernetes session', exact=True).wait_for()
                link = page.locator(f'a[href="#/status/recordings/{recording_id}"]')
                expect(link).to_have_text(f'Pod {operation} session')
                expect(page.locator('a[href^="#/manage/users/"]').first).to_have_text(grant['username'])
                expect(page.locator('a[href^="#/manage/targets/"]').first).to_have_text(grant['username'])
                body = page.locator('body').inner_text()
                check(label + ': visible operation and workload attribution',
                      all(value in body for value in ['Authenticated as', 'Connected to',
                          'Disconnected', evidence['namespace'], 'streaming'])
                      and (operation != 'exec' or '/bin/sh -i' in body))
                path = output / (label + '-session.png')
                page.screenshot(path=str(path))
                case['screenshots'].append(str(path))
                link.click()
                page.locator('.toolbar:not(.invisible) input[type=range]').wait_for()
                expect(page.get_by_role('heading', name='session recording', exact=True)).to_be_visible()
                expect(page.locator('.pause-overlay')).to_be_visible()

                metadata = fetch(page, f'recordings/{recording_id}')
                case['metadata'] = json.loads(metadata['metadata'])
                check(label + ': terminal metadata matches captured operation',
                      metadata['kind'] == 'Terminal' and metadata['generation'] >= 3
                      and case['metadata'] == recording['metadata'])
                data = fetch(page, f'recordings/{recording_id}/data', as_json=False)
                check(label + ': retained events match original TTY evidence',
                      [json.loads(line) for line in data.splitlines()] == recording['events'])
                case['data_sha256'] = hashlib.sha256(data.encode()).hexdigest()
                index = [json.loads(line) for line in
                         fetch(page, f'recordings/{recording_id}/index', as_json=False).splitlines()]
                sizes = [item for item in index if item['type'] == 'resize']
                duration = next(item['time'] for item in index if item['type'] == 'end')
                case['duration'] = duration
                check(label + ': index preserves requested resize sequence',
                      [[item['rows'], item['cols']] for item in sizes][-3:] == stream['sizes'])

                # Observe resize transitions during normal playback, not just seeks.
                page.evaluate(f'''() => {{
                    window.replaySizes = [];
                    const sample = () => {{
                        const size = ({GEOMETRY})();
                        const previous = window.replaySizes.at(-1);
                        if (size && (!previous || previous.rows !== size.rows || previous.cols !== size.cols))
                            window.replaySizes.push(size);
                    }};
                    window.replayObserver = new MutationObserver(sample);
                    window.replayObserver.observe(document.querySelector('.xterm-screen'),
                        {{attributes: true, childList: true, subtree: true}});
                    sample();
                }}''')
                page.locator('.toolbar button').first.click()
                expect(page.locator('.pause-overlay')).not_to_be_attached()
                page.wait_for_function('() => Number(document.querySelector(".toolbar input").value) >= 99.999',
                                       timeout=max(15000, int(duration * 1000 + 10000)))
                marker = 'remote:' + label + '-after-interrupt'
                expect(page.locator('.xterm-rows')).to_contain_text(marker)
                rendered = page.locator('.xterm-rows').inner_text()
                check(label + ': playback shows TTY, dimensions and Ctrl-C recovery',
                      all(text in rendered for text in ['terminal:True:True', '^C',
                          '31 97', '43 113', '24 80', 'remote:' + label + '-before', marker]))
                observed = page.evaluate('window.replaySizes')
                case['playback_sizes'] = observed
                check(label + ': playback renders ordered terminal dimensions',
                      [[size['rows'], size['cols']] for size in observed][-3:] == stream['sizes'])
                page.evaluate('window.replayObserver.disconnect()')
                # The player remains in playing mode at EOF; explicitly pause.
                page.locator('.toolbar button').first.click()
                expect(page.locator('.pause-overlay')).to_be_visible()
                end_text = rendered

                for position, size in enumerate(sizes[-3:]):
                    next_time = sizes[-3:][position + 1]['time'] if position < 2 else duration
                    timestamp = (size['time'] + next_time) / 2
                    seek(page, timestamp * 100 / duration)
                    geometry = wait_size(page, size['rows'], size['cols'])
                    case['seeks'].append({'time': timestamp, **geometry})
                    check(label + f': seek restores {size["rows"]}x{size["cols"]}',
                          geometry['rows'] == size['rows'] and geometry['cols'] == size['cols'])
                    if position == 0:
                        frozen = page.locator('.toolbar input[type=range]').input_value()
                        page.wait_for_timeout(250)  # Paused before EOF, with more events available.
                        check(label + ': pause holds position',
                              page.locator('.toolbar input[type=range]').input_value() == frozen)
                    if position == 1:
                        path = output / (label + '-43x113.png')
                        page.screenshot(path=str(path))
                        case['screenshots'].append(str(path))

                seek(page, 100)
                expect(page.locator('.xterm-rows')).to_have_text(end_text, use_inner_text=True)
                check(label + ': backward/forward seek restores screen without duplication',
                      page.locator('.xterm-rows').inner_text() == end_text)
                wait_size(page, 24, 80)
                page.set_viewport_size({'width': 1050, 'height': 800})
                page.wait_for_function('() => window.innerWidth === 1050 && window.innerHeight === 800')
                page.evaluate('''() => new Promise(resolve => requestAnimationFrame(() =>
                    requestAnimationFrame(() => requestAnimationFrame(resolve))))''')
                geometry = wait_size(page, 24, 80)
                check(label + ': browser resize preserves recorded rows and columns',
                      geometry['rows'] == 24 and geometry['cols'] == 80)
                expect(page.locator('.xterm-rows')).to_have_text(end_text, use_inner_text=True)
                path = output / (label + '-final.png')
                page.screenshot(path=str(path))
                case['screenshots'].append(str(path))
                page.set_viewport_size({'width': 1440, 'height': 1100})
                print(label + ': replay and attribution passed', flush=True)

            check('four distinct per-grant recording identities',
                  len(result['recordings']) == 4
                  and len({item['username'] for item in result['recordings']}) == 4
                  and {(item['case']) for item in result['recordings']} == {
                      'exec-revocation', 'attach-revocation', 'exec-expiry', 'attach-expiry'})
            check('no browser JavaScript errors', not errors)
            check('recording requests have no HTTP failures', all(item['status'] < 400 for item in responses))
            check('player exercised byte-range reads', any(item['status'] == 206 for item in responses))
            result['responses'] = responses
            result['page_errors'] = errors
        except Exception as error:
            result['failure'] = {'type': type(error).__name__, 'message': str(error)}
            result['responses'] = responses
            result['page_errors'] = errors
            page.screenshot(path=str(output / 'failure.png'))
            raise
        finally:
            context.close()
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', required=True, help='tty-results.json from the live TTY harness')
    parser.add_argument('--url', default='https://localhost:9240', help='Loopback HTTPS admin listener')
    parser.add_argument('--state', default='.state/kubernetes-poc', help='Fixture state directory')
    parser.add_argument('--lima', help='Read fixture files inside this Lima VM instead of locally')
    parser.add_argument('--channel', default='chrome', help='Installed Playwright Chromium channel')
    parser.add_argument('--output', default='.state/kubernetes-replay', help='Private JSON/screenshot directory')
    args = parser.parse_args()
    args.url = args.url.rstrip('/')
    origin = urlsplit(args.url)
    if (origin.scheme != 'https' or origin.hostname not in ('localhost', '127.0.0.1', '::1')
            or origin.username or origin.password or origin.path or origin.query or origin.fragment):
        parser.error('--url must be a loopback HTTPS origin for the disposable fixture')
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = {'validated_at': datetime.now(timezone.utc).isoformat(),
              'checks': [], 'recordings': [], 'source_evidence': str(Path(args.evidence)),
              'passed': False}
    try:
        validate(args, json.loads(Path(args.evidence).read_text()), result)
        result['passed'] = True
    finally:
        path = output / 'results.json'
        path.write_text(json.dumps(result, indent=2) + '\n')
        path.chmod(0o600)
    print(f'{len(result["checks"])} browser acceptance checks passed; evidence: {path}')


if __name__ == '__main__':
    main()
