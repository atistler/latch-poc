"""Compatibility facade for the original Linux/Windows coordinator pair."""
from latch_api.target_access import (KubernetesTargetAdapter, LinuxTargetAdapter, TargetAccess,
                                     WindowsTargetAdapter, _ISSUE_LOCK)


class OSTargetAccess(TargetAccess):
    def __init__(self, linux, windows, kubernetes=None):
        self.linux, self.windows = linux, windows
        self.kubernetes = kubernetes
        adapters = [LinuxTargetAdapter(linux), WindowsTargetAdapter(windows)]
        if kubernetes is not None:
            adapters.append(KubernetesTargetAdapter(kubernetes))
        super().__init__(adapters)
