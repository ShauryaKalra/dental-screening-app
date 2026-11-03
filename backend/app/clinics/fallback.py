"""Tries the main provider and, if it cannot answer, the backup. Only a failure triggers the backup, never an empty list."""
import logging

from .base import ClinicProvider, ProviderError, RawClinic

log = logging.getLogger("dental.clinics")


class FallbackProvider:
    def __init__(self, primary: ClinicProvider, backup: ClinicProvider):
        self.primary, self.backup = primary, backup
        self.name, self.label = primary.name, primary.label
        self.lists_clinics, self.cacheable = True, primary.cacheable and backup.cacheable

    async def search(self, lat: float, lng: float, radius_m: int, limit: int) -> list[RawClinic]:
        try:
            return await self.primary.search(lat, lng, radius_m, limit)
        except ProviderError as e:
            log.warning("primary clinic provider failed, trying backup", extra={"provider": self.primary.name, "reason": str(e)})
            return await self.backup.search(lat, lng, radius_m, limit)
