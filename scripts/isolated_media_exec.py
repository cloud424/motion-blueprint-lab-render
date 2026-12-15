"""Require a private route-free Linux namespace, then disallow socket creation in all descendants."""
import ctypes as C
import errno
import os
from pathlib import Path
import socket
import subprocess
import sys

interfaces = {line.split(":", 1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]}
if interfaces != {"lo"} or len(Path("/proc/net/route").read_text().splitlines()) > 1:
    raise SystemExit("NON_ISOLATED_NETWORK_REFUSED")
os.closerange(3, os.sysconf("SC_OPEN_MAX"))
for fd in (0, 1, 2):
    if os.path.exists(f"/proc/self/fd/{fd}") and os.readlink(f"/proc/self/fd/{fd}").startswith("socket:"):
        raise SystemExit("INHERITED_SOCKET_REFUSED")
lib = C.CDLL("libseccomp.so.2", use_errno=True)
lib.seccomp_init.argtypes = [C.c_uint32]
lib.seccomp_init.restype = C.c_void_p
lib.seccomp_rule_add.argtypes = [C.c_void_p,C.c_uint32,C.c_int,C.c_uint]
lib.seccomp_load.argtypes = [C.c_void_p]
lib.seccomp_release.argtypes = [C.c_void_p]
ctx = lib.seccomp_init(0x7fff0000)
if not ctx: raise SystemExit("SECCOMP_UNAVAILABLE")
for name in [b"socket", b"socketpair", b"connect", b"io_uring_setup", b"io_uring_enter", b"io_uring_register"]:
    n = lib.seccomp_syscall_resolve_name(name)
    if n < 0 or lib.seccomp_rule_add(ctx,0x00050000 | errno.EPERM,n,0) != 0:
        raise SystemExit("SECCOMP_RULE_FAILED")
if lib.seccomp_load(ctx) != 0: raise SystemExit("SECCOMP_LOAD_FAILED")
lib.seccomp_release(ctx)
probe = "import socket,errno\nfor family in (socket.AF_INET,socket.AF_INET6,socket.AF_UNIX):\n try: socket.socket(family,socket.SOCK_STREAM)\n except OSError as e: assert e.errno == errno.EPERM\n else: raise SystemExit('SOCKET_NOT_DENIED')\nprint('OFFLINE_CHILD_IPV4_IPV6_UNIX_PASS')"
env = {k:os.environ[k] for k in ("LANG","LC_ALL") if k in os.environ}
env.update(PATH="/usr/bin:/bin", HOME=str(Path.cwd()), TMPDIR="/tmp", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
subprocess.run([sys.executable,"-c",probe],env=env,check=True)
if len(sys.argv) > 1: os.execve(sys.argv[1],sys.argv[1:],env)
