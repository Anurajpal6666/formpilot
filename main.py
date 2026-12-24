"""CLI entry point to start the FormPilot Phase 1 FastAPI server."""

import uvicorn

from formpilot.config import settings


def main() -> None:
    uvicorn.run(
        "formpilot.api:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
