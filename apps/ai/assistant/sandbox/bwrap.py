"""
Bubblewrap (bwrap) sandbox: a few milliseconds to start, no daemon, no image.

The job runs in fresh namespaces (no network, own process tree, own /tmp) with only the system Python runtime mounted
read-only. The server's files (the project, .env, the database, /home, /var) simply do not exist inside; the environment
is empty, so the API key and the secret key are not inherited; memory, CPU time and file sizes are limited; a wall-clock
timeout kills the whole process group.

Standard-library Python only (the system python3, not the project's virtual environment).
It is probed once: when bubblewrap is missing or the kernel does not allow unprivileged namespaces (many containers), the
sandbox is unavailable and the tools that need it are not offered. It never falls back to a plain subprocess.
"""
import json
import os
import resource
import shutil
import signal
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from .base import MAX_OUTPUT, SandboxResult, SandboxUnavailable
from .harness import HARNESS

RUNTIME_DIRS = ('/usr', '/lib', '/lib64', '/bin', '/sbin')      # what Python needs; nothing of the project, /var, /home or /etc


def _clip(path: Path) -> str:
    text = path.read_bytes().decode(errors='replace') if path.exists() else ''
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + '\n…[output cut]'


class BubblewrapSandbox:
    name = 'bwrap'

    def __init__(self, bwrap: str, python: str):
        self.bwrap, self.python = bwrap, python

    def _command(self, data_dir: str) -> list[str]:
        cmd = [self.bwrap, '--unshare-all', '--die-with-parent', '--new-session', '--clearenv']
        for d in RUNTIME_DIRS:
            if os.path.islink(d):                                   # merged /usr: /bin -> usr/bin
                cmd += ['--symlink', os.readlink(d), d]
            elif os.path.isdir(d):
                cmd += ['--ro-bind', d, d]
        cmd += ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--ro-bind', data_dir, '/data', '--chdir', '/tmp',
                '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'HOME', '/tmp', '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
                self.python, '-I', '/data/main.py']
        return cmd

    def run(self, job: dict, timeout: float) -> SandboxResult:
        memory = int(settings.ASSISTANT_SANDBOX_MEMORY_MB) * 1024 * 1024

        def limits():                                               # applied to bwrap and inherited by the job
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            resource.setrlimit(resource.RLIMIT_CPU, (int(timeout) + 2, int(timeout) + 2))
            resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024 * 1024, 8 * 1024 * 1024))   # caps captured output too
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

        with tempfile.TemporaryDirectory(prefix='erp-sbx-') as tmp:
            Path(tmp, 'main.py').write_text(HARNESS, encoding='utf-8')
            Path(tmp, 'job.json').write_text(json.dumps({**job, 'seconds': timeout}, default=str), encoding='utf-8')
            os.chmod(tmp, 0o755)
            out, err = Path(tmp + '.out'), Path(tmp + '.err')
            try:
                with open(out, 'wb') as fo, open(err, 'wb') as fe:
                    proc = subprocess.Popen(self._command(tmp), stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, env={},
                                            preexec_fn=limits, start_new_session=True)
                    try:
                        code, timed_out = proc.wait(timeout=timeout), False
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)         # the whole tree
                        proc.wait()
                        code, timed_out = 124, True
                return SandboxResult(_clip(out), _clip(err), code, timed_out)
            finally:
                out.unlink(missing_ok=True)
                err.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def probe() -> BubblewrapSandbox | None:
    """A working sandbox, or None. Tried once per process: it must really run Python and really have no network."""
    bwrap = shutil.which('bwrap')
    python = settings.ASSISTANT_SANDBOX_PYTHON
    if not bwrap or not os.path.exists(python):
        return None
    sandbox = BubblewrapSandbox(bwrap, python)
    try:
        result = sandbox.run({'mode': 'python', 'code': "print('sandbox-ok')", 'tables': {}}, timeout=5)
    except Exception:  # noqa: BLE001
        return None
    return sandbox if result.exit_code == 0 and 'sandbox-ok' in result.stdout else None


def require() -> BubblewrapSandbox:
    sandbox = probe()
    if sandbox is None:
        raise SandboxUnavailable('No sandbox on this server (bubblewrap is missing or not allowed here).')
    return sandbox
