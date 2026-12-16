"""Private transport child uses cwd-relative UDS, including long Unicode paths."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import time
from openbi.domain.hashing import parse_json, canonical_json
from .ipc_peer import peer_uid
from .errors import RuntimeFailure
from .ipc_deadline import bounded_timeout, DEFAULT_TIMEOUT_SECONDS

def exchange(message, timeout=DEFAULT_TIMEOUT_SECONDS):
    timeout=bounded_timeout(timeout)
    deadline=time.monotonic()+timeout
    path=Path('admin.sock')
    if path.is_symlink() or not path.exists(): raise RuntimeFailure('not_ready')
    info=path.stat()
    if info.st_uid!=os.geteuid() or info.st_mode & 0o077: raise RuntimeFailure('unsafe_data_dir',2)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as channel:
        def remaining():
            value=deadline-time.monotonic()
            if value <= 0: raise RuntimeFailure('not_ready')
            channel.settimeout(value)
        try:
            remaining()
            channel.connect('admin.sock')
            if peer_uid(channel)!=os.geteuid(): raise RuntimeFailure('access_denied')
            remaining()
            channel.sendall(canonical_json(message)+b'\n')
            data=bytearray()
            while b'\n' not in data:
                remaining()
                block=channel.recv(4096)
                if not block: raise RuntimeFailure('not_ready')
                data.extend(block)
                if len(data)>1024*1024: raise RuntimeFailure('resource_limit')
            return parse_json(bytes(data).split(b'\n',1)[0])
        except (OSError,ValueError): raise RuntimeFailure('not_ready') from None

class DeadlineParser(argparse.ArgumentParser):
    def error(self, message):
        raise RuntimeFailure('invalid_contract', 3)

def main():
    try:
        parser=DeadlineParser()
        parser.add_argument('--timeout-seconds',type=float,default=DEFAULT_TIMEOUT_SECONDS)
        timeout=bounded_timeout(parser.parse_args().timeout_seconds)
        data=sys.stdin.buffer.readline(65537)
        if len(data)>65536: raise RuntimeFailure('resource_limit')
        reply=exchange(parse_json(data),timeout=timeout);print(json.dumps(reply));return 0
    except RuntimeFailure as error: print(json.dumps(error.envelope()));return error.exit_code
    except Exception: print(json.dumps(RuntimeFailure('invalid_contract').envelope()));return 1

if __name__=='__main__': sys.exit(main())
