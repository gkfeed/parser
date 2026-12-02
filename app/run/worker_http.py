import asyncio
import os

from app.configs.workers import http_parsers
from app.core.parser_id import ParserId
from app.core.worker import run_worker
from app.utils.logging import configure_logging

if __name__ == "__main__":
    configure_logging()
    parser_types = http_parsers
    if os.environ.get("WORKER_HTTP_SKIP_INSTAGRAM") == "1":
        parser_types = [
            parser_type for parser_type in http_parsers if parser_type != ParserId.INST
        ]

    while True:
        for parser_type in parser_types:
            asyncio.run(run_worker(parser_type))
