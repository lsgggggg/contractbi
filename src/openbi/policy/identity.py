"""Installation identities come from verified OS peers, never request JSON."""
from dataclasses import dataclass
from pathlib import Path
import os
import errno
import socket
import stat
import struct
import sys
from openbi.storage.errors import StateError

@dataclass(frozen=True)
class PeerIdentity:
    uid: int
    actor_id: str
    instance_nonce: str

class InstallationIdentity:
    def __init__(self,actor_id,instance_nonce,uid=None):
        self.actor_id,self.instance_nonce=actor_id,instance_nonce
        self.uid=os.geteuid() if uid is None else uid
    def verify(self,peer: PeerIdentity):
        import hmac
        if peer.uid!=self.uid or peer.actor_id!=self.actor_id or not hmac.compare_digest(peer.instance_nonce,self.instance_nonce):
            raise StateError('access_denied')
        return self.actor_id
    def from_socket(self,connection,nonce):
        if hasattr(connection,'getpeereid'):
            uid,_=connection.getpeereid()
        elif sys.platform=='darwin':
            # getpeereid is a native peer query, not a JSON uid supplied by a caller.
            import ctypes
            libc=ctypes.CDLL(None,use_errno=True)
            uid,gid=ctypes.c_uint(),ctypes.c_uint()
            if libc.getpeereid(connection.fileno(),ctypes.byref(uid),ctypes.byref(gid))!=0:
                raise StateError('access_denied')
            uid=uid.value
        elif hasattr(socket,'SO_PEERCRED'):
            _,uid,_=struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        else: raise StateError('unsafe_data_dir')
        peer=PeerIdentity(uid,self.actor_id,nonce)
        self.verify(peer)
        return peer

class PermissionGate:
    """Fail closed on an ownership-ignoring mount until independent ACL evidence exists.

    Synthetic tests use a memory secret store. There is no environment switch to
    disable this production gate and no automatic move to another volume.
    """
    @staticmethod
    def mount_flags(path):
        if sys.platform!='darwin': return os.statvfs(path).f_flag
        # Darwin statvfs omits MNT_IGNORE_OWNERSHIP. Use the native statfs64 ABI.
        import ctypes as ct
        class StatFS(ct.Structure):
            _fields_=[('bsize',ct.c_uint32),('iosize',ct.c_int32),
                      ('blocks',ct.c_uint64),('bfree',ct.c_uint64),('bavail',ct.c_uint64),
                      ('files',ct.c_uint64),('ffree',ct.c_uint64),('fsid',ct.c_int32*2),
                      ('owner',ct.c_uint32),('type',ct.c_uint32),('flags',ct.c_uint32),
                      ('subtype',ct.c_uint32),('fstype',ct.c_char*16),
                      ('mountpoint',ct.c_char*1024),('source',ct.c_char*1024),
                      ('flags_ext',ct.c_uint32),('reserved',ct.c_uint32*7)]
        libc=ct.CDLL(None,use_errno=True)
        native=getattr(libc,'statfs$INODE64',libc.statfs)
        native.argtypes=[ct.c_char_p,ct.POINTER(StatFS)];native.restype=ct.c_int
        value=StatFS()
        if native(os.fsencode(path),ct.byref(value))!=0: raise StateError('unsafe_data_dir')
        return value.flags
    @staticmethod
    def acl_state(path):
        if sys.platform!='darwin':
            try:
                names=os.listxattr(path)
                return {'status':'extended' if 'system.posix_acl_access' in names else 'empty','entries':None}
            except OSError: return {'status':'unknown','entries':None}
        import ctypes as ct
        try:
            before=Path(path).lstat()
            if stat.S_ISLNK(before.st_mode):return {'status':'unknown','entries':None}
        except OSError:return {'status':'unknown','entries':None}
        libc=ct.CDLL(None,use_errno=True)
        libc.acl_get_file.argtypes=[ct.c_char_p,ct.c_int];libc.acl_get_file.restype=ct.c_void_p
        libc.acl_get_entry.argtypes=[ct.c_void_p,ct.c_int,ct.POINTER(ct.c_void_p)];libc.acl_get_entry.restype=ct.c_int
        libc.acl_free.argtypes=[ct.c_void_p];libc.acl_free.restype=ct.c_int
        ct.set_errno(0)
        acl=libc.acl_get_file(os.fsencode(path),0x100)
        native_errno=ct.get_errno()
        try:
            try:after=Path(path).lstat()
            except OSError:return {'status':'unknown','entries':None}
            if (stat.S_ISLNK(after.st_mode) or
                (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino)):
                return {'status':'unknown','entries':None}
            if not acl:
                # Darwin reports an unstored extended ACL as NULL/ENOENT.
                # Missing or replaced objects were rejected above; all other
                # errors stay unknown and cannot satisfy the isolation gate.
                return {'status':'empty','entries':0} if native_errno==errno.ENOENT else {'status':'unknown','entries':None}
            entry=ct.c_void_p();count=0;flag=0
            while True:
                result=libc.acl_get_entry(acl,flag,ct.byref(entry))
                if result==-1:
                    # Darwin returns EINVAL after the last entry, including an empty ACL.
                    if ct.get_errno()==22:break
                    return {'status':'unknown','entries':None}
                count+=1;flag=-1
                if count>128:return {'status':'unknown','entries':None}
            return {'status':'empty' if count==0 else 'extended','entries':count}
        finally:
            if acl:libc.acl_free(acl)
    def inspect(self,path: Path):
        path=Path(path).absolute()
        if not path.is_dir() or path.resolve()!=path: raise StateError('unsafe_data_dir')
        st=path.lstat()
        flags=self.mount_flags(path)
        ignore_ownership=bool(flags & 0x200000) if sys.platform=='darwin' else False
        acl=self.acl_state(path)
        try:after=path.lstat()
        except OSError:raise StateError('unsafe_data_dir') from None
        consistent=(st.st_dev,st.st_ino,st.st_uid,st.st_gid,st.st_mode)==(after.st_dev,after.st_ino,after.st_uid,after.st_gid,after.st_mode)
        private=consistent and stat.S_ISDIR(after.st_mode) and st.st_uid==os.geteuid() and (st.st_mode & 0o077)==0
        return {'effective_uid':os.geteuid(),'effective_gid':os.getegid(),
                'device_id':st.st_dev,'inode':st.st_ino,'identity_consistent':consistent,'mode':oct(st.st_mode & 0o777),
                'ignores_ownership':ignore_ownership,'owner_matches':st.st_uid==os.geteuid(),
                'private_mode':private,'acl':acl,'effective_isolation':private and not ignore_ownership and acl['status']=='empty',
                'second_identity_probe':'unavailable' if ignore_ownership else 'mode_enforced'}
    def require(self,path):
        evidence=self.inspect(path)
        if not evidence['effective_isolation']: raise StateError('unsafe_data_dir')
        return evidence
