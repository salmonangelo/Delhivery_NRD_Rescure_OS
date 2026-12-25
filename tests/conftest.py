from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Add repo root and each microservice root so unique package names resolve cleanly.
for path in [
    ROOT,
    ROOT / "services" / "tms-adapter",
    ROOT / "services" / "safety-guard",
    ROOT / "services" / "ops-audit",
    ROOT / "services" / "orchestrator",
    ROOT / "services" / "api-gateway",
]:
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)
