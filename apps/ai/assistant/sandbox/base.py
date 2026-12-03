"""What a sandbox is to the rest of the assistant."""
from dataclasses import dataclass
from typing import Protocol

MAX_OUTPUT = 20_000        # characters of output given back; the rest is cut


class SandboxUnavailable(Exception):
    """No safe way to run code on this server (bubblewrap missing or not allowed). The tools that need it are not offered."""


@dataclass
class SandboxResult:
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False


class Sandbox(Protocol):
    name: str

    def run(self, job: dict, timeout: float) -> SandboxResult:
        """Runs the standard-library job in `harness.py` with `job` as its only input (a JSON-able dict) and nothing else
        visible: no network, no files of the server, no environment variables."""
        ...
