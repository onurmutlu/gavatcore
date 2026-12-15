"""
🎨 GAVATCore Global Theme & Design Token System (Python)
========================================================

Merkezi tema, font ve görsel stil yapılandırması.
MiniApp'teki `web/miniapp/theme.css` ile senkronizedir.
Terminal CLI betikleri (setup_yayincilara_auth.py, launcher'lar vb.)
ve API yanıtlarında ortak görünüm standardı sağlar.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any, Optional


# ── FONT VE RENK SABİTLERİ ──────────────────────────────────────────

FONTS: dict[str, str] = {
    "outfit": "'Outfit', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
    "inter": "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
    "jakarta": "'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif",
    "system": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
    "mono": "'JetBrains Mono', 'Fira Code', 'Courier New', monospace",
}

DEFAULT_FONT = "outfit"

# ANSI Terminal Renk Kodları (Modern 256/TrueColor destekli)
_HAS_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


class TerminalColors:
    RESET = "\033[0m" if _HAS_COLOR else ""
    BOLD = "\033[1m" if _HAS_COLOR else ""
    DIM = "\033[2m" if _HAS_COLOR else ""
    ITALIC = "\033[3m" if _HAS_COLOR else ""
    UNDERLINE = "\033[4m" if _HAS_COLOR else ""

    # Primary / Brand
    PURPLE = "\033[38;2;121;40;202m" if _HAS_COLOR else ""
    PINK = "\033[38;2;255;0;128m" if _HAS_COLOR else ""
    CYAN = "\033[38;2;0;242;254m" if _HAS_COLOR else ""
    GOLD = "\033[38;2;245;158;11m" if _HAS_COLOR else ""

    # Status
    GREEN = "\033[38;2;16;185;129m" if _HAS_COLOR else ""
    RED = "\033[38;2;239;68;68m" if _HAS_COLOR else ""
    YELLOW = "\033[38;2;245;158;11m" if _HAS_COLOR else ""
    GRAY = "\033[38;2;148;163;184m" if _HAS_COLOR else ""
    WHITE = "\033[38;2;248;250;252m" if _HAS_COLOR else ""


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    primary: str
    secondary: str
    accent: str
    font_sans: str
    font_mono: str

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "primary": self.primary,
            "secondary": self.secondary,
            "accent": self.accent,
            "font_sans": self.font_sans,
            "font_mono": self.font_mono,
        }


THEMES: dict[str, ThemeTokens] = {
    "violet": ThemeTokens(
        name="GavatCore Violet (Default)",
        primary="#7928ca",
        secondary="#ff0080",
        accent="#00f2fe",
        font_sans=FONTS["outfit"],
        font_mono=FONTS["mono"],
    ),
    "cyberpunk": ThemeTokens(
        name="Cyberpunk Neon",
        primary="#00f2fe",
        secondary="#ff007f",
        accent="#ffe600",
        font_sans=FONTS["jakarta"],
        font_mono=FONTS["mono"],
    ),
    "midnight": ThemeTokens(
        name="Midnight Navy",
        primary="#3b82f6",
        secondary="#8b5cf6",
        accent="#38bdf8",
        font_sans=FONTS["inter"],
        font_mono=FONTS["mono"],
    ),
    "emerald": ThemeTokens(
        name="Emerald Hacker",
        primary="#10b981",
        secondary="#059669",
        accent="#34d399",
        font_sans=FONTS["outfit"],
        font_mono=FONTS["mono"],
    ),
}


def get_theme(name: Optional[str] = None) -> ThemeTokens:
    """Belirtilen temayı döner, varsayılan 'violet'"""
    if name and name.lower() in THEMES:
        return THEMES[name.lower()]
    return THEMES["violet"]


def print_banner(
    title: str,
    subtitle: str = "",
    icon: str = "🚀",
    width: int = 60,
    theme_name: str = "violet",
) -> None:
    """Terminal için şık ve markalı GAVATCore başlığı yazdırır."""
    tc = TerminalColors
    border = "=" * width
    theme = get_theme(theme_name)

    print()
    print(f"{tc.BOLD}{tc.PINK}{icon} {border}{tc.RESET}")
    print(f"{tc.BOLD}{tc.WHITE}   {title.upper()}{tc.RESET}")
    if subtitle:
        print(f"{tc.GRAY}   {subtitle}{tc.RESET}")
    print(f"{tc.BOLD}{tc.PURPLE}   [Tema: {theme.name} | Font: {DEFAULT_FONT.title()}]{tc.RESET}")
    print(f"{tc.BOLD}{tc.PINK}   {border}{tc.RESET}")


def print_info_row(label: str, value: Any, icon: str = "•") -> None:
    """Biçimlendirilmiş tek satırlık bilgi yazdırır."""
    tc = TerminalColors
    print(f"{tc.GRAY}{icon} {label}:{tc.RESET} {tc.BOLD}{tc.WHITE}{value}{tc.RESET}")


def print_success(message: str) -> None:
    """Başarı mesajı yazdırır."""
    tc = TerminalColors
    print(f"{tc.GREEN}✅ {message}{tc.RESET}")


def print_warning(message: str) -> None:
    """Uyarı mesajı yazdırır."""
    tc = TerminalColors
    print(f"{tc.YELLOW}⚠️  {message}{tc.RESET}")


def print_error(message: str) -> None:
    """Hata mesajı yazdırır."""
    tc = TerminalColors
    print(f"{tc.RED}❌ {message}{tc.RESET}")

