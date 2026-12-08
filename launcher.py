"""Spuštění bundlu s trvalým logem i při chybě importu před vytvořením UI."""

import faulthandler
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys


def main():
    log_dir = Path.home() / "Library" / "Logs" / "Docs Writer"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "startup.log"
    file_handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=2)
    handlers = [file_handler]
    if sys.stderr and hasattr(sys.stderr, "isatty") and sys.stderr.isatty():
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s", force=True)
    # Otevřený soubor v append módu musí zůstat naživu po celou dobu aplikace.
    with (log_dir / "native-crash.log").open("a", encoding="utf-8") as crash_log:
        faulthandler.enable(file=crash_log)
        try:
            logging.info("Starting Docs Writer")
            from docs_writer import main as run_app
            run_app(smoke_test="--smoke-test" in sys.argv)
            logging.info("Docs Writer closed cleanly")
        except Exception:
            logging.exception("Docs Writer could not start; log: %s", log_path)
            raise
        finally:
            faulthandler.disable()


if __name__ == "__main__":
    main()
