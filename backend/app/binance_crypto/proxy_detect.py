"""Read-only System HTTP/HTTPS Proxy Auto-Detection (Windows / macOS / Env).

Inspects existing environment variables or OS system proxy settings without ever writing
to the Windows registry, macOS network preferences, or modifying localhost traffic.
"""
from __future__ import annotations

import os
import platform
import subprocess
from typing import Any, Dict, Optional


def _normalize_proxy_url(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Handle Windows multi-protocol format like "http=127.0.0.1:7890;https=127.0.0.1:7890"
    if "=" in s and "://" not in s:
        parts = {}
        for seg in s.split(";"):
            if "=" in seg:
                k, v = seg.split("=", 1)
                parts[k.strip().lower()] = v.strip()
        s = parts.get("https") or parts.get("http") or ""
        if not s:
            return None
    if "://" not in s:
        s = f"http://{s}"
    return s


def detect_system_proxy() -> Dict[str, Any]:
    """Return read-only detected proxy configuration (source, url, localhost_bypassed)."""
    for env_key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        val = _normalize_proxy_url(os.environ.get(env_key))
        if val:
            return {
                "detected": True,
                "source": f"env:{env_key}",
                "proxy_url": val,
                "localhost_bypassed": True,
            }

    sys_name = platform.system().lower()
    if sys_name == "windows":
        try:
            cmd = (
                "$s=Get-ItemProperty -LiteralPath "
                "'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings' "
                "-ErrorAction Stop; "
                "if ($s.ProxyEnable -eq 1 -and $s.ProxyServer) { Write-Output $s.ProxyServer }"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", cmd],
                timeout=2.0,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            val = _normalize_proxy_url(out)
            if val:
                return {
                    "detected": True,
                    "source": "windows_internet_settings",
                    "proxy_url": val,
                    "localhost_bypassed": True,
                }
        except Exception:
            pass
    elif sys_name == "darwin":
        try:
            out = subprocess.check_output(
                ["scutil", "--proxy"],
                timeout=2.0,
                text=True,
                stderr=subprocess.DEVNULL,
            )
            lines = {
                k.strip(): v.strip()
                for line in out.splitlines()
                if ":" in line
                for k, v in [line.split(":", 1)]
            }
            if lines.get("HTTPSEnable") == "1" and lines.get("HTTPSProxy") and lines.get("HTTPSPort"):
                return {
                    "detected": True,
                    "source": "macos_scutil",
                    "proxy_url": f"http://{lines['HTTPSProxy']}:{lines['HTTPSPort']}",
                    "localhost_bypassed": True,
                }
            if lines.get("HTTPEnable") == "1" and lines.get("HTTPProxy") and lines.get("HTTPPort"):
                return {
                    "detected": True,
                    "source": "macos_scutil",
                    "proxy_url": f"http://{lines['HTTPProxy']}:{lines['HTTPPort']}",
                    "localhost_bypassed": True,
                }
        except Exception:
            pass

    return {
        "detected": False,
        "source": "direct",
        "proxy_url": None,
        "localhost_bypassed": True,
    }
