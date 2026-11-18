# -*- coding: utf-8 -*-
"""审计日志与路径会话反查。

借鉴 GrClean 的安全设计：
1. 审计日志：每次动作写 audit.jsonl（时间/动作/路径/结果/详情），可追溯。
2. 会话反查：外部传入的是会话 id，删除前用 id 反查已校验的绝对路径，
   杜绝伪造路径（例如把系统关键路径伪装成缓存）。
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
import uuid
from typing import Callable, Dict, Optional


def default_audit_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "CCleaner", "audit.jsonl")


class AuditLog:
    """只追加的 JSONL 审计日志，线程安全。"""

    def __init__(self, path: Optional[str] = None, enabled: bool = True):
        self.path = path or default_audit_path()
        self.enabled = enabled
        self._lock = threading.Lock()

    def record(self, action: str, path: str, result: str,
               detail: str = "") -> None:
        if not self.enabled:
            return
        entry = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "action": action,
            "path": path,
            "result": result,
            "detail": detail,
        }
        try:
            with self._lock:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with io.open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass  # 审计失败不应阻断清理，但绝不伪造记录

    def tail(self, n: int = 50) -> list:
        try:
            with io.open(self.path, "r", encoding="utf-8") as fh:
                lines = fh.readlines()
            return [json.loads(x) for x in lines[-n:] if x.strip()]
        except (OSError, ValueError):
            return []


class PathRegistry:
    """会话内路径注册表：register 返回 id，resolve 反查真实绝对路径。

    只有经过 register（内部做绝对路径 + 保护规则校验）的路径才会被接受；
    resolve 时再次校验，因此调用方无法传入任意伪造路径。
    """

    def __init__(self, validator: Optional[Callable[[str], bool]] = None):
        self._validator = validator
        self._map: Dict[str, str] = {}
        self._lock = threading.Lock()

    @staticmethod
    def normalize(path: str) -> str:
        return os.path.normpath(os.path.abspath(path))

    def _valid(self, path: str) -> bool:
        if not path or not isinstance(path, str):
            return False
        # 必须先校验原始输入：abspath 会把相对路径变成绝对路径，绕过伪造检测
        if not os.path.isabs(path):
            return False
        norm = self.normalize(path)
        if not os.path.isabs(norm):
            return False
        if self._validator and not self._validator(norm):
            return False
        return True

    def validate(self, path: str) -> bool:
        """公开校验入口：确认路径是已标准化、非伪造且通过保护规则的绝对路径。"""
        return self._valid(path)

    def register(self, path: str) -> Optional[str]:
        """注册一个已校验的绝对路径，返回会话 id；非法路径返回 None。"""
        if not self._valid(path):
            return None
        norm = self.normalize(path)
        token = uuid.uuid4().hex
        with self._lock:
            self._map[token] = norm
        return token

    def resolve(self, token: str) -> Optional[str]:
        """用会话 id 反查真实绝对路径；id 不存在或路径失效时返回 None。"""
        with self._lock:
            path = self._map.get(token)
        if not path:
            return None
        if not self._valid(path):
            return None
        return path

    def revoke(self, token: str) -> None:
        with self._lock:
            self._map.pop(token, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._map)
