from __future__ import annotations

import os
import sys

import uvicorn

SOURCE_FOLDER = "src"
PYTHON_PATH_VARIABLE = "PYTHONPATH"
MAIN_MODULE = "__main__"
APP_FACTORY = "curator.app:create_app"
LOOPBACK_HOST = "127.0.0.1"
DEVELOPMENT_PORT = 8000
WINDOWS_PLATFORM = "win32"
WINDOWS_LOOP_FACTORY = "curator._windows_event_loop:selector_loop_factory"
DEFAULT_LOOP = "auto"

_SRC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), SOURCE_FOLDER)
sys.path.insert(0, _SRC_DIR)
_INHERITED_PATH = os.environ.get(PYTHON_PATH_VARIABLE)
os.environ[PYTHON_PATH_VARIABLE] = _SRC_DIR if _INHERITED_PATH is None else os.pathsep.join((_SRC_DIR, _INHERITED_PATH))

if __name__ == MAIN_MODULE:
    uvicorn.run(
        APP_FACTORY,
        factory=True,
        host=LOOPBACK_HOST,
        port=DEVELOPMENT_PORT,
        reload=True,
        reload_dirs=[_SRC_DIR],
        loop=WINDOWS_LOOP_FACTORY if sys.platform == WINDOWS_PLATFORM else DEFAULT_LOOP,
    )
