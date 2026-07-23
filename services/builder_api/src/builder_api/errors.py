class BuilderDomainError(Exception):
    pass


class ResourceNotFound(BuilderDomainError):
    pass


class Conflict(BuilderDomainError):
    pass


class InvalidRequest(BuilderDomainError):
    pass
