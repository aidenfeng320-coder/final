"""在 PyCharm 里右键本文件 → 运行 'run_app'，会自动在浏览器打开图形界面。
关闭：点 PyCharm 运行窗口左侧的红色方块 ■。"""

import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

PORT = 8501
URL = f"http://localhost:{PORT}"
app = Path(__file__).resolve().parent / "app.py"

# headless=true：跳过 Streamlit 首次运行时询问邮箱的提示（否则在 PyCharm 里会卡住）
proc = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(app),
                         "--server.headless", "true", "--server.port", str(PORT),
                         "--browser.gatherUsageStats", "false"])
try:
    for _ in range(60):
        try:
            urllib.request.urlopen(URL, timeout=1)
            break
        except Exception:
            if proc.poll() is not None:
                sys.exit("启动失败，请看上面的错误信息（常见原因：没有运行 pip install -r requirements.txt）")
            time.sleep(1)
    print(f"\n界面已启动：{URL}  （浏览器没自动打开的话，手动复制这个地址打开）\n")
    webbrowser.open(URL)
    proc.wait()
except KeyboardInterrupt:
    pass
finally:
    proc.terminate()
