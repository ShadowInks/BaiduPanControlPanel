import os
import tempfile
from pathlib import Path

_TEST_DATA = Path(tempfile.mkdtemp(prefix="baidu-pan-test-"))
os.environ["BAIDU_PAN_DATA"] = str(_TEST_DATA)
