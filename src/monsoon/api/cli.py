"""Run the local ASGI server."""

import argparse
import logging

import uvicorn
from uvicorn.config import LOG_LEVELS

from monsoon.api.app import create_app
from monsoon.api.settings import APISettings


def cli(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m monsoon serve", description=__doc__)
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args(argv)
    supplied = {
        name: getattr(args, name) for name in ("host", "port") if getattr(args, name) is not None
    }
    settings = APISettings(**supplied)
    logging.basicConfig(level=LOG_LEVELS[settings.log_level], format="%(message)s")
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        proxy_headers=False,
        access_log=False,
    )
