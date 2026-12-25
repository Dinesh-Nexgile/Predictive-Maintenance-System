"""Safe failures. Only public message fields may cross the HTTP boundary."""

TITLES = {
    "VALIDATION_FAILED": "Check the highlighted fields.",
    "REASON_REQUIRED": "Provide a reason.",
    "INVALID_TRANSITION": "The requested state change is not available.",
    "SESSION_EXPIRED": "Sign in to continue.",
    "PERMISSION_DENIED": "This action is not available.",
    "NOT_ASSIGNED": "You are not assigned to this work.",
    "CSRF_FAILED": "Refresh your session and try again.",
    "NOT_FOUND": "Record not found.",
    "VERSION_CONFLICT": "This record has changed. Review the current version.",
    "IDEMPOTENCY_MISMATCH": "This key was already used with different input.",
    "RECOMMENDATION_SUPERSEDED": "Review the current recommendation.",
    "INSUFFICIENT_STOCK": "Recheck available stock.",
    "PLAN_OUT_OF_DATE": "Refresh this plan before applying it.",
    "MODEL_TARGETS_MISSED": "The model did not meet qualification criteria.",
    "FILE_TOO_LARGE": "This request exceeds the size limit.",
    "FILE_TYPE_REJECTED": "The content type is not supported.",
    "TOO_MANY_ATTEMPTS": "Too many attempts. Try again later.",
    "DATABASE_BUSY": "The database is busy. Try again shortly.",
    "DEMO_RESETTING": "The demo is being reset.",
    "INTERNAL_ERROR": "An unexpected error occurred. Quote the reference number.",
}


class Problem(Exception):
    def __init__(self, status: int, code: str, title: str | None = None, **extra):
        self.status = status
        self.code = code
        self.title = title or TITLES.get(code, "Request failed.")
        self.extra = extra
        super().__init__(code)
