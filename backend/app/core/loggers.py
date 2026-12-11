import logging

from rich.logging import RichHandler

# Configure basic logging with RichHandler
logging.basicConfig(
    level="NOTSET",
    format="%(message)s",
    datefmt="[%X]",
    handlers=[RichHandler(rich_tracebacks=True)],  # Enable rich tracebacks
)

logger = logging.getLogger("kamilora_backend")
