"""Serves TempestRead for a normal browser, to work on the interface.

    .venv\\Scripts\\python tools\\dev.py <data folder> [port]
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tempestread.api import Api  # noqa: E402
from tempestread.core import paths  # noqa: E402
from tempestread.server import Server  # noqa: E402

folder = Path(sys.argv[1]).resolve()
folder.mkdir(parents=True, exist_ok=True)
api = Api(folder, open_url=print)
server = Server(api, paths.resource("ui"), folder / "covers", int(sys.argv[2]) if len(sys.argv) > 2 else 0, key="dev")
server.start()
api._start()
print(server.url, flush=True)
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    server.close()
    api._close()
