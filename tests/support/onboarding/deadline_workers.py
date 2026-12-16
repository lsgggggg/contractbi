"""Importable spawn targets, used only to exercise bounded process lifetime."""
import time
from openbi.connections.data_worker import worker as _worker


def delayed_worker(*args):
    time.sleep(10.2)
    _worker(*args)


def stalled_worker(*args):
    time.sleep(60)
