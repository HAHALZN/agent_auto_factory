class TaskNotFound(KeyError):
    pass


class TaskConflict(ValueError):
    pass


class InvalidTaskTransition(ValueError):
    pass
