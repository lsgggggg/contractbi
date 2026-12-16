"""Unix peer UID checks without management DTO/configuration imports."""
import ctypes
import socket
import struct
import sys
from .errors import RuntimeFailure

def peer_uid(connection):
    if hasattr(connection,'getpeereid'): return connection.getpeereid()[0]
    if sys.platform=='darwin':
        lib=ctypes.CDLL(None,use_errno=True);uid,gid=ctypes.c_uint(),ctypes.c_uint()
        if lib.getpeereid(connection.fileno(),ctypes.byref(uid),ctypes.byref(gid))!=0:
            raise RuntimeFailure('access_denied')
        return uid.value
    if hasattr(socket,'SO_PEERCRED'):
        return struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
    raise RuntimeFailure('unsafe_data_dir',2)
