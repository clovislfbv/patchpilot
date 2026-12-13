"""datekit 1.0.0 - utilitaires de dates ISO (paquet jouet du registre PatchPilot)."""

import datetime
import re

__version__ = "1.0.0"

# VULNÉRABLE (PPSA-2026-0003) : groupe imbriqué (\d+)+ -> backtracking catastrophique (ReDoS)
_DATE_RE = re.compile(r"^((\d+)+)-(\d{2})-(\d{2})$")


def parse_date(s: str) -> datetime.date:
    """Parse une date 'AAAA-MM-JJ'. Lève ValueError si le format est invalide."""
    m = _DATE_RE.match(s.strip())
    if not m:
        raise ValueError(f"date invalide : {s!r}")
    return datetime.date(int(m.group(1)), int(m.group(3)), int(m.group(4)))


def format_date(d: datetime.date, fmt: str = "%d/%m/%Y") -> str:
    """Formate une date (par défaut au format français JJ/MM/AAAA)."""
    return d.strftime(fmt)
