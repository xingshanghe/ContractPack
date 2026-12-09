"""Immutable session binding for agent tool handlers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from contractpack.observe.runs import resolve_under

_NO_PACKAGE = "no active package; call parse_contract first"


def no_package_error() -> dict[str, object]:
    return {"ok": False, "error": _NO_PACKAGE}


@dataclass(frozen=True)
class ToolSession:
    """Process/host binding: output root + optional active run under that root."""

    out_root: Path
    active_run: str = ""
    profile: str | None = None
    config: Path | None = None
    sets: tuple[str, ...] = ()
    no_model: bool | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "out_root", Path(self.out_root))
        if self.config is not None:
            object.__setattr__(self, "config", Path(self.config))
        object.__setattr__(self, "active_run", (self.active_run or "").strip().lstrip("/\\"))
        if self.profile is not None:
            prof = str(self.profile).strip()
            object.__setattr__(self, "profile", prof or None)
        object.__setattr__(self, "sets", tuple(self.sets or ()))

    def ensure_out_root(self) -> ToolSession:
        """Return a session whose ``out_root`` is resolved and exists on disk."""
        root = self.out_root.resolve()
        root.mkdir(parents=True, exist_ok=True)
        if root == self.out_root:
            return self
        return replace(self, out_root=root)

    def with_active_run(self, rel: str) -> ToolSession:
        cleaned = (rel or "").strip().lstrip("/\\")
        return replace(self, active_run=cleaned)

    def with_profile(self, profile: str | None) -> ToolSession:
        return replace(self, profile=(str(profile).strip() or None) if profile is not None else None)

    def resolve_package_dir(self) -> Path | None:
        """Return directory containing ``contract-package.json``, or None."""
        root = self.out_root.resolve()
        if self.active_run:
            target = resolve_under(root, self.active_run)
            if target is None:
                return None
            if (target / "contract-package.json").is_file():
                return target
            return None
        if (root / "contract-package.json").is_file():
            return root
        return None
