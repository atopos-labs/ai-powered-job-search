"""Tie discovery subprocess trees to the FastAPI worker lifetime on Windows."""

from __future__ import annotations

import ctypes
import logging
import os
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)
_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_SYNCHRONIZE = 0x00100000
_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _assign_existing_descendants(job: int, root_pid: int, kernel32: Any) -> None:
    """Catch children that started in the brief interval before job assignment."""
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    kernel32.IsProcessInJob.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == _INVALID_HANDLE_VALUE:
        raise OSError(ctypes.get_last_error(), "Could not enumerate discovery worker descendants")
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(entry)
        children: dict[int, list[int]] = {}
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                children.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
        pending = list(children.get(root_pid, []))
        descendants: set[int] = set()
        while pending:
            pid = pending.pop()
            if pid in descendants or pid == root_pid:
                continue
            descendants.add(pid)
            pending.extend(children.get(pid, []))

        for pid in descendants:
            child = kernel32.OpenProcess(
                _PROCESS_TERMINATE | _PROCESS_SET_QUOTA | _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_SYNCHRONIZE,
                False,
                pid,
            )
            if not child:
                # A child may have exited after the process snapshot was taken.
                error = ctypes.get_last_error()
                if error in (87, 1168):  # invalid parameter / not found
                    continue
                raise OSError(error, f"Could not open discovery descendant PID {pid}")
            try:
                exit_code = wintypes.DWORD()
                if kernel32.GetExitCodeProcess(child, ctypes.byref(exit_code)) and exit_code.value != 259:
                    continue
                if not kernel32.AssignProcessToJobObject(job, child):
                    error = ctypes.get_last_error()
                    # Children started after the parent was assigned can already belong to this job.
                    assigned = wintypes.BOOL()
                    if kernel32.IsProcessInJob(child, job, ctypes.byref(assigned)) and assigned.value:
                        continue
                    # A process can exit between GetExitCodeProcess and assignment.
                    if kernel32.GetExitCodeProcess(child, ctypes.byref(exit_code)) and exit_code.value != 259:
                        continue
                    raise OSError(error, f"Could not assign discovery descendant PID {pid}")
            finally:
                kernel32.CloseHandle(child)
    finally:
        kernel32.CloseHandle(snapshot)


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def attach_process_tree(process: Any) -> int | None:
    """Attach a started child to an auto-terminating Windows Job Object."""
    if os.name != "nt":
        return None

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "Could not create discovery worker Job Object")
    info = _ExtendedLimitInformation()
    info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise OSError(error, "Could not configure discovery worker Job Object")

    child = kernel32.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, int(process.pid))
    if not child:
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise OSError(error, f"Could not open discovery worker PID {process.pid}")
    try:
        if not kernel32.AssignProcessToJobObject(job, child):
            raise OSError(ctypes.get_last_error(), f"Could not assign discovery worker PID {process.pid}")
        _assign_existing_descendants(int(job), int(process.pid), kernel32)
    except Exception:
        kernel32.CloseHandle(job)
        raise
    finally:
        kernel32.CloseHandle(child)
    return int(job)


def close_job_handles(handles: list[int]) -> None:
    if os.name != "nt":
        handles.clear()
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    for handle in handles:
        if handle:
            kernel32.CloseHandle(wintypes.HANDLE(handle))
    handles.clear()
