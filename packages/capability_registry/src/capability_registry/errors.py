class RegistryError(ValueError):
    """Base error for registry contract violations."""


class CapabilityNotFound(RegistryError):
    pass


class DuplicateCapability(RegistryError):
    pass


class ManifestValidationError(RegistryError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))
