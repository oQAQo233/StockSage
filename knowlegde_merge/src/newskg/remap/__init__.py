"""将既有新闻知识图谱重标为 Schema.org 实体类与 Schema.org 关系/动作类。"""

from .pipeline import run_remap

__all__ = ["run_remap"]
