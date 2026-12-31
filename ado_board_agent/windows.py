"""What Windows does differently: finding a program, and ending one together with everything it has started."""
import ctypes
import errno
import os
import subprocess
import time
from ctypes import wintypes

CREATE_SUSPENDED = 4
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
kernel32.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.GetShortPathNameW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
ntdll = ctypes.WinDLL("ntdll")
ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)


class Accounting(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 4), ("faults", wintypes.DWORD), ("total", wintypes.DWORD),
                ("active", wintypes.DWORD), ("terminated", wintypes.DWORD)]


def short_name(folder):
    """The last part of a folder as Windows shortens it, such as JONATH~1, or as it is if there is no short form."""
    found = ctypes.create_unicode_buffer(32768)
    kernel32.GetShortPathNameW(folder, found, len(found))
    return os.path.basename((found.value or folder).rstrip("\\/"))


def program(name, cwd=None):
    """The file to start for a command. Windows itself would look in the current folder first, which can hold a
    program that somebody committed, and would not find commands that end in .cmd."""
    endings = ["", *os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep)]
    if not os.path.splitext(name)[1]:
        endings.remove("")
    if os.path.dirname(name):
        folders = [os.path.abspath(cwd or ".")]
    else:
        folders = [f.strip('"') for f in os.environ.get("PATH", "").split(os.pathsep)]
    for folder in filter(os.path.isabs, folders):
        for ending in endings:
            file = os.path.join(folder, name + ending)
            if os.path.isfile(file):
                return file
    raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))


def start(command, cwd, **options):
    """(process, function that ends it and everything it has started). The process is put in a job before it runs,
    so nothing that it starts is outside."""
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    p = None
    try:
        p = subprocess.Popen([program(command[0], cwd), *command[1:]], cwd=cwd, creationflags=CREATE_SUSPENDED, **options)
        if not kernel32.AssignProcessToJobObject(job, int(p._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        if ntdll.NtResumeProcess(int(p._handle)):
            raise OSError(errno.EPERM, "Windows did not let it run")
    except BaseException:
        if p:
            p.kill()
            p.wait()
        kernel32.CloseHandle(job)
        raise

    def end():
        kernel32.TerminateJobObject(job, 1)
        # Windows ends them a moment later, and until then their files cannot be deleted.
        state, limit = Accounting(active=1), time.monotonic() + 5
        while state.active and time.monotonic() < limit:
            if not kernel32.QueryInformationJobObject(job, 1, ctypes.byref(state), ctypes.sizeof(state), None):
                break
            time.sleep(0.01)
        kernel32.CloseHandle(job)

    return p, end
