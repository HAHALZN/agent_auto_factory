class RuntimeDomainError(Exception):
    """Base class for expected runtime service failures."""


class ResourceNotFound(RuntimeDomainError):
    pass


class Conflict(RuntimeDomainError):
    pass


class InvalidRunRequest(RuntimeDomainError):
    pass
