"""python -m sandbox: serve the stand-ins."""

import argparse
import logging

import uvicorn

from sandbox.app import Settings, create_sandbox


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m sandbox", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8061)
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(
        create_sandbox(Settings()),
        host=options.host,
        port=options.port,
        access_log=False,
    )


main()
