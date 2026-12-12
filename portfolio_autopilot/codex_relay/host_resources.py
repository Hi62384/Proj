"""Read-only Windows host memory diagnostics for WSL startup failures."""
import os


def memory_snapshot():
    if os.name != 'nt':
        return {}
    try:
        import ctypes
        from ctypes import wintypes

        class PerformanceInfo(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    'CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal',
                    'PhysicalAvailable', 'SystemCache', 'KernelTotal',
                    'KernelPaged', 'KernelNonpaged', 'PageSize')
            ] + [(name, wintypes.DWORD) for name in (
                'HandleCount', 'ProcessCount', 'ThreadCount')]

        info = PerformanceInfo()
        info.cb = ctypes.sizeof(info)
        get_info = ctypes.WinDLL('psapi', use_last_error=True).GetPerformanceInfo
        get_info.argtypes = [ctypes.POINTER(PerformanceInfo), wintypes.DWORD]
        get_info.restype = wintypes.BOOL
        if not get_info(ctypes.byref(info), info.cb) or not info.PageSize:
            return {}
        mib = lambda pages: pages * info.PageSize // (1024 * 1024)
        return {
            'physical_available_mib': mib(info.PhysicalAvailable),
            'physical_total_mib': mib(info.PhysicalTotal),
            'commit_used_mib': mib(info.CommitTotal),
            'commit_limit_mib': mib(info.CommitLimit),
            'commit_headroom_mib': mib(max(0, info.CommitLimit - info.CommitTotal)),
        }
    except (OSError, AttributeError, ImportError, ValueError):
        return {}


def startup_advice(snapshot):
    if snapshot:
        prefix = (
            f"Available physical RAM: {snapshot['physical_available_mib']} MiB; "
            f"system commit headroom: {snapshot['commit_headroom_mib']} MiB "
            f"of {snapshot['commit_limit_mib']} MiB limit. "
        )
    else:
        prefix = 'Host memory counters unavailable. '
    return (prefix + 'Check Task Manager > Performance > Memory (Available and Committed), '
            'page-file capacity, and running WSL distributions. Close unneeded work '
            'yourself if necessary, then retry. No sandbox or system settings were changed.')
