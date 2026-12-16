"""Bounded native fixture budgets; transport deadlines remain explicit."""
from openbi.runtime.ipc_deadline import PARENT_GRACE_SECONDS
from openbi.runtime.lifecycle import STARTUP_TIMEOUT_SECONDS

IPC_TIMEOUT_SECONDS = 60
# A cold interpreter is launched before the client's transport deadline begins.
IPC_PROCESS_TIMEOUT_SECONDS = STARTUP_TIMEOUT_SECONDS + IPC_TIMEOUT_SECONDS + PARENT_GRACE_SECONDS


def client_argv(interpreter):
    return [interpreter, '-m', 'openbi.runtime.ipc_client',
            '--timeout-seconds', str(IPC_TIMEOUT_SECONDS)]
