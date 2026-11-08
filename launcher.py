"""Windows entry point for the bundled Plastic Bottle ERP application."""
from __future__ import annotations
import logging
import os
import socket
import threading
import time
import webbrowser
from pathlib import Path

from backend.app import app
import uvicorn


def choose_port() -> int:
    preferred = int(os.environ.get('ERP_PORT', '8000'))
    for port in [preferred] + [p for p in range(8001, 8031) if p != preferred]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(('127.0.0.1', port)) != 0:
                return port
    raise RuntimeError('No available local port between 8000 and 8030')


def main() -> None:
    log_dir = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'PlasticBottleERP' / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        filename=log_dir / 'erp.log',
        encoding='utf-8',
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )
    port = choose_port()
    url = f'http://127.0.0.1:{port}/'

    def open_browser() -> None:
        time.sleep(2.0)
        webbrowser.open(url)

    threading.Thread(target=open_browser, daemon=True).start()
    print('Plastic Bottle ERP is starting...')
    print(f'Open: {url}')
    print('Keep this window open while using the ERP.')
    print(f'Log: {log_dir / "erp.log"}')
    uvicorn.run(app, host='127.0.0.1', port=port, log_level='info')


if __name__ == '__main__':
    main()
