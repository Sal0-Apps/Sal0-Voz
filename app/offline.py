"""Deny Internet sockets in standalone Linux inference processes and descendants."""
import ctypes as c
import errno
import socket


def restrict_network():
    # Apply before importing native ML libraries. Preserve Unix sockets, pipes
    # and files for local IPC. The API and independent downloader stay online.
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_load.argtypes = [c.c_void_p]
    lib.seccomp_release.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None

    class Comparison(c.Structure):
        _fields_ = [("arg", c.c_uint), ("op", c.c_int), ("a", c.c_uint64), ("b", c.c_uint64)]

    lib.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Comparison)]
    context = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not context:
        raise RuntimeError("Não foi possível iniciar o isolamento de rede do motor.")
    try:
        syscall = lib.seccomp_syscall_resolve_name(b"socket")
        for family in (socket.AF_INET, socket.AF_INET6):
            equal = Comparison(0, 4, family, 0)  # SCMP_CMP_EQ
            if lib.seccomp_rule_add_array(context, 0x50000 | errno.EPERM, syscall, 1, c.byref(equal)):
                raise RuntimeError("Falha ao configurar a restrição de rede do motor.")
        if lib.seccomp_load(context):
            raise RuntimeError("O sistema não permitiu ativar o modo offline do motor.")
    finally:
        lib.seccomp_release(context)
