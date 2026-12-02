"""在 PyCharm 里右键本文件 → Run 'run_app'，会自动在浏览器打开图形界面。
关闭：点 PyCharm 运行窗口左侧的红色方块 ■。"""

import subprocess
import sys
from pathlib import Path

app = Path(__file__).resolve().parent / "app.py"
subprocess.run([sys.executable, "-m", "streamlit", "run", str(app),
                "--server.headless", "false", "--browser.gatherUsageStats", "false"])
