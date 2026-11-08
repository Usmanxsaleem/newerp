"""NewERP desktop application.

Starts the local ERP server and shows it in its own application window.
Only one copy runs at a time; opening it again just shows another window on
the same data. A backup is taken when the app starts (at most every 12 hours)
and every time it is closed.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

os.environ.setdefault('ERP_DESKTOP', '1')

from backend import db  # noqa: E402  (must come after ERP_DESKTOP is set)

APP_TITLE = 'NewERP — Plastic Bottle Manufacturing'
LOCK_PORT = 47613  # holding this port means "an instance is running"
PORT_FILE = db.DB_PATH.parent / 'server.port'


def setup_logging() -> logging.Logger:
    handler = logging.handlers.RotatingFileHandler(db.LOG_DIR / 'newerp.log', maxBytes=2_000_000, backupCount=5, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    if not getattr(sys, 'frozen', False):
        logging.getLogger().addHandler(logging.StreamHandler())
    return logging.getLogger('newerp.launcher')


def acquire_single_instance() -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def wait_until_up(url: str, timeout: float = 40) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + 'api/health', timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def show_window(url: str, log: logging.Logger, on_closed=None) -> bool:
    """Open the app window. Returns False if no embedded browser is available."""
    try:
        import webview
    except Exception as exc:
        log.warning('pywebview not available (%s); using the web browser instead', exc)
        return False
    try:
        settings = getattr(webview, 'settings', None)
        if isinstance(settings, dict):
            settings['ALLOW_DOWNLOADS'] = True
            settings['OPEN_DEVTOOLS_IN_DEBUG'] = False
        kwargs = dict(width=1400, height=880, min_size=(1024, 640), text_select=True)
        try:
            webview.create_window(APP_TITLE, url, maximized=True, **kwargs)
        except TypeError:  # older pywebview without the maximized option
            webview.create_window(APP_TITLE, url, **kwargs)
        storage = db.DB_PATH.parent / 'webview'
        storage.mkdir(exist_ok=True)
        webview.start(private_mode=False, storage_path=str(storage))
        return True
    except Exception:
        log.exception('Could not open the application window; using the web browser instead')
        return False


def browser_mode(url: str, server, log: logging.Logger) -> None:
    """Fallback when the embedded window is unavailable: use the default browser and stop when the page is closed."""
    from backend.api_system import LAST_HEARTBEAT
    webbrowser.open(url)
    LAST_HEARTBEAT['t'] = time.time() + 120  # grace period while the browser starts
    while not server.should_exit:
        time.sleep(5)
        if time.time() - LAST_HEARTBEAT['t'] > 90:
            log.info('Browser page closed; stopping server')
            break


def main() -> None:
    log = setup_logging()
    log.info('Starting NewERP (data: %s)', db.DB_PATH)
    lock = acquire_single_instance()
    if lock is None:
        # Already running: just open another window on the running server.
        try:
            port = int(PORT_FILE.read_text().strip())
            url = f'http://127.0.0.1:{port}/'
            if wait_until_up(url, 5):
                if not show_window(url, log):
                    webbrowser.open(url)
                return
        except Exception:
            pass
        log.error('Another copy seems to be running but is not answering.')
        return

    from backend.app import app  # creates/upgrades the database
    import uvicorn

    try:
        b = db.auto_backup_if_due()
        if b:
            log.info('Start-up backup: %s', b)
    except Exception:
        log.exception('Start-up backup failed')

    port = free_port()
    url = f'http://127.0.0.1:{port}/'
    PORT_FILE.write_text(str(port))
    config = uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning', log_config=None, access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name='erp-server', daemon=True)
    thread.start()
    if not wait_until_up(url):
        log.error('Server did not start')
        webbrowser.open(url)
    try:
        if not show_window(url, log):
            browser_mode(url, server, log)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        try:
            p = db.create_backup('auto-exit')
            log.info('Exit backup: %s', p)
        except Exception:
            log.exception('Exit backup failed')
        db.checkpoint()
        try:
            PORT_FILE.unlink()
        except OSError:
            pass
        lock.close()
        log.info('NewERP closed')


if __name__ == '__main__':
    main()
