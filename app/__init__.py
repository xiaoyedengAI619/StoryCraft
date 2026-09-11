"""
App 模块初始化文件
"""

# ⚠️ 离线策略必须在**任何**子模块被导入之前确定：chromadb / transformers 会抢先导入
# huggingface_hub，把 HF_HUB_OFFLINE 固化成常量，之后改环境变量对本进程无效。
# 详见 app/hf_offline.py 的模块说明（本地有模型却因联网超时加载失败的真实故障）。
from app.hf_offline import configure_hf_offline as _configure_hf_offline

_configure_hf_offline()

__version__ = "1.0.0"
