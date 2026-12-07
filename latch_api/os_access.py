"""Compatibility facade for the original Linux/Windows coordinator pair."""
from latch_api.target_access import (LinuxTargetAdapter, TargetAccess,
                                     WindowsTargetAdapter, _ISSUE_LOCK)


class OSTargetAccess(TargetAccess):
    def __init__(self, linux, windows):
        self.linux, self.windows = linux, windows
        super().__init__((LinuxTargetAdapter(linux), WindowsTargetAdapter(windows)))
