#!/usr/bin/env python
# -*- coding: utf-8 -*-

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

def init_logs(logsrep, programme, niveau):
    if not logsrep:
        raise ValueError("Le répertoire de logs (LOGS_PATH) n'est pas configuré.")
        
    logsfile = Path(logsrep) / f"{programme}.log"
    logger = logging.getLogger(programme)
    logger.setLevel(getattr(logging, niveau.upper()))

    formatter = logging.Formatter('%(asctime)s :: %(levelname)s :: %(message)s')
    
    # 10 Mo max, 1 backup
    file_handler = RotatingFileHandler(logsfile, 'a', 10000000, 1, encoding='utf-8')
    file_handler.setLevel(getattr(logging, niveau.upper()))
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(getattr(logging, niveau.upper()))
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    logger.debug('Le logger est configuré avec succès !')