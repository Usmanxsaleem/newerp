from pathlib import Path
import logging
import os
import sys

from backend.app import app
import uvicorn


def configure_logging():
    base = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'PlasticBottleERP' / 'logs'
    base.mkdir(parents=True, exist_ok=True)
    log_file = base / 'erp.log'
    handlers = [logging.FileHandler(log_file, encoding='utf-8')]
    if not getattr(sys, 'frozen', False):
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    return log_file


if __name__ == '__main__':
    log_file = configure_logging()
    try:
        port = int(os.environ.get('ERP_PORT', '8000'))
        uvicorn.run(app, host='127.0.0.1', port=port, log_level='info', log_config=None)
    except Exception:
        logging.exception('ERP server failed to start. See %s', log_file)
        raise
