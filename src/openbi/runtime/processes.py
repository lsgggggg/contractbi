"""Own only a process group created by this launcher; never target a port PID."""
from dataclasses import dataclass
import os
import signal
import subprocess
import time


def identity(pid):
    try:
        p=subprocess.run(['ps','-p',str(pid),'-o','lstart=','-o','stat='],capture_output=True,text=True,timeout=3)
        value=p.stdout.strip()
        return ' '.join(value.split()[:-1]) if p.returncode==0 and value and not value.split()[-1].startswith('Z') else None
    except (OSError,subprocess.SubprocessError): return None

def command_line(pid):
    try:
        p=subprocess.run(['ps','-p',str(pid),'-o','command='],capture_output=True,text=True,timeout=3)
        return p.stdout.strip() if p.returncode==0 else ''
    except (OSError,subprocess.SubprocessError): return ''

def group_members(pgid):
    try:
        p=subprocess.run(['ps','-axo','pid=,pgid=,rss='],capture_output=True,text=True,timeout=3)
        rows=[tuple(map(int,line.split())) for line in p.stdout.splitlines() if len(line.split())==3]
        return [(pid,rss*1024) for pid,group,rss in rows if group==pgid]
    except (OSError,ValueError,subprocess.SubprocessError): return []

@dataclass(frozen=True)
class OwnedProcess:
    pid: int
    started: str
    nonce: str
    def matches(self):
        try:
            return (self.pid>1 and self.pid!=os.getpid() and identity(self.pid)==self.started
                    and os.getpgid(self.pid)==self.pid and self.nonce in command_line(self.pid))
        except OSError: return False
    def stop(self, grace=10):
        if not self.matches(): return False
        members={pid:identity(pid) for pid,_ in group_members(self.pid)}
        os.killpg(self.pid,signal.SIGTERM)
        deadline=time.monotonic()+grace
        while time.monotonic()<deadline and any(stamp and identity(pid)==stamp for pid,stamp in members.items()):
            time.sleep(0.05)
        for pid,stamp in members.items():
            try:
                if stamp and identity(pid)==stamp and os.getpgid(pid)==self.pid: os.kill(pid,signal.SIGKILL)
            except ProcessLookupError: pass
        return True
