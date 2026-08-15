"""WPFleet Script Registry.

Provides versioned, allow-listed scripts and parameter validation for SSM execution.
PRD §9.2: "Use predefined SSM documents or tightly controlled command templates. Reject arbitrary shell input from users."
PRD §17: "Use versioned, allow-listed scripts rather than arbitrary commands."
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import logging
from pathlib import Path
import re
import shlex
from typing import Any, Dict, List, Optional, Union

from app.core.exceptions import (
    ScriptNotFoundError,
    ScriptRegistryError,
    ScriptValidationError,
)

logger = logging.getLogger(__name__)

# Base path for script files (repo_root/scripts)
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent.parent / "scripts"


def _compute_sha256(content: str) -> str:
    """Compute SHA-256 hexadecimal digest of text content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass
class Script:
    """Versioned script template with schema-validated parameters."""

    id: str
    filename: str
    version: str
    parameter_schema: Dict[str, Any] = field(default_factory=dict)
    sha256_hash: str = ""
    content: str = ""
    description: str = ""

    def __post_init__(self) -> None:
        """Calculate content hash if content is present and hash was omitted."""
        if self.content and not self.sha256_hash:
            self.sha256_hash = _compute_sha256(self.content)

    def validate_parameters(
        self, parameters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Validate parameter dictionary against parameter_schema.

        Args:
            parameters: Dictionary of parameter key-values provided by caller.

        Returns:
            Dictionary of validated parameter values with defaults populated.

        Raises:
            ScriptValidationError: If unknown keys, missing required keys,
                                  type errors, NUL bytes, or unescaped newlines are detected.
        """
        raw_params = parameters.copy() if parameters is not None else {}
        validated: Dict[str, Any] = {}

        # 1. Reject unknown parameter keys
        allowed_keys = set(self.parameter_schema.keys())
        provided_keys = set(raw_params.keys())
        unknown_keys = provided_keys - allowed_keys
        if unknown_keys:
            raise ScriptValidationError(
                f"Unknown parameter key(s) for script '{self.id}': {sorted(list(unknown_keys))}. "
                f"Allowed parameters: {sorted(list(allowed_keys))}"
            )

        # 2. Validate declared parameters
        for name, spec in self.parameter_schema.items():
            expected_type = spec.get("type", "str")
            required = spec.get("required", True)
            default = spec.get("default", None)

            if name not in raw_params:
                if required and default is None:
                    raise ScriptValidationError(
                        f"Missing required parameter '{name}' for script '{self.id}'"
                    )
                validated[name] = default
                continue

            val = raw_params[name]

            # Type checking
            if expected_type in ("str", str):
                if not isinstance(val, str):
                    raise ScriptValidationError(
                        f"Parameter '{name}' must be a string, got {type(val).__name__}"
                    )
                # Injection safety checks
                if "\x00" in val:
                    raise ScriptValidationError(
                        f"Parameter '{name}' contains forbidden NUL byte"
                    )
                if "\n" in val or "\r" in val:
                    raise ScriptValidationError(
                        f"Parameter '{name}' contains forbidden newline character"
                    )
                validated[name] = val

            elif expected_type in ("int", int):
                if isinstance(val, bool) or not isinstance(val, int):
                    raise ScriptValidationError(
                        f"Parameter '{name}' must be an integer, got {type(val).__name__}"
                    )
                validated[name] = val

            elif expected_type in ("bool", bool):
                if not isinstance(val, bool):
                    raise ScriptValidationError(
                        f"Parameter '{name}' must be a boolean, got {type(val).__name__}"
                    )
                validated[name] = val

            elif expected_type in ("float", float):
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    raise ScriptValidationError(
                        f"Parameter '{name}' must be a float or int, got {type(val).__name__}"
                    )
                validated[name] = float(val)

            else:
                # Fallback for generic or unspecified type
                str_val = str(val)
                if "\x00" in str_val:
                    raise ScriptValidationError(
                        f"Parameter '{name}' contains forbidden NUL byte"
                    )
                if "\n" in str_val or "\r" in str_val:
                    raise ScriptValidationError(
                        f"Parameter '{name}' contains forbidden newline character"
                    )
                validated[name] = val

        return validated

    def render(self, parameters: Optional[Dict[str, Any]] = None) -> str:
        """Validate parameters, quote values safely, and interpolate into template.

        Args:
            parameters: Raw parameter dictionary.

        Returns:
            Rendered, fully-quoted shell script string safe for SSM execution.

        Raises:
            ScriptValidationError: If parameter validation fails.
        """
        validated = self.validate_parameters(parameters)

        # Shell-quote all values
        quoted_params: Dict[str, str] = {}
        for k, v in validated.items():
            if v is None:
                quoted_params[k] = "''"
            elif isinstance(v, bool):
                quoted_params[k] = "'true'" if v else "'false'"
            elif isinstance(v, (int, float)):
                quoted_params[k] = shlex.quote(str(v))
            else:
                quoted_params[k] = shlex.quote(str(v))

        # Build injected header with parameter exports
        header_lines = [
            f"# === Injected Parameters: {self.id} (v{self.version}) ===",
        ]
        for k, quoted_val in quoted_params.items():
            header_lines.append(f"{k}={quoted_val}")
            header_lines.append(f"{k.upper()}={quoted_val}")
            header_lines.append(f"export {k}")
            header_lines.append(f"export {k.upper()}")
        header_lines.append("# ==================================================\n")
        header_block = "\n".join(header_lines)

        # Template placeholder interpolation
        rendered = self.content
        for k, quoted_val in quoted_params.items():
            # Interpolate ${key}, ${KEY}
            rendered = rendered.replace(f"${{{k}}}", quoted_val)
            rendered = rendered.replace(f"${{{k.upper()}}}", quoted_val)
            # Interpolate {{key}}, {{KEY}}
            rendered = rendered.replace(f"{{{{{k}}}}}", quoted_val)
            rendered = rendered.replace(f"{{{{{k.upper()}}}}}", quoted_val)
            # Interpolate {key}, {KEY}
            rendered = rendered.replace(f"{{{k}}}", quoted_val)
            rendered = rendered.replace(f"{{{k.upper()}}}", quoted_val)
            # Interpolate $key, $KEY (word boundary)
            rendered = re.sub(
                rf"(?<![a-zA-Z0-9_])\${re.escape(k)}(?![a-zA-Z0-9_])",
                quoted_val,
                rendered,
            )
            rendered = re.sub(
                rf"(?<![a-zA-Z0-9_])\${re.escape(k.upper())}(?![a-zA-Z0-9_])",
                quoted_val,
                rendered,
            )

        # Insert header block right after shebang if present
        if rendered.startswith("#!"):
            shebang_end = rendered.find("\n")
            if shebang_end != -1:
                rendered = (
                    rendered[: shebang_end + 1]
                    + header_block
                    + rendered[shebang_end + 1 :]
                )
            else:
                rendered = rendered + "\n" + header_block
        else:
            rendered = header_block + rendered

        return rendered


# ===========================================================================
# Built-in Script Definitions
# ===========================================================================

BUILTIN_SCRIPTS: List[Script] = [
    Script(
        id="system_discovery",
        filename="system_discovery.sh",
        version="1.0.0",
        description="Gathers system metadata, OS info, webserver and PHP runtime details.",
        parameter_schema={
            "target_dir": {
                "type": "str",
                "required": False,
                "default": "/var/www",
                "description": "Base directory to inspect",
            },
            "scan_depth": {
                "type": "int",
                "required": False,
                "default": 2,
                "description": "Directory search depth",
            },
        },
    ),
    Script(
        id="discover_wordpress",
        filename="discover_wordpress.sh",
        version="1.0.0",
        description="Scans for WordPress installations and extracts site metadata.",
        parameter_schema={
            "search_path": {
                "type": "str",
                "required": False,
                "default": "/var/www/html",
                "description": "Root path to scan for WordPress installations",
            },
            "max_depth": {
                "type": "int",
                "required": False,
                "default": 4,
                "description": "Maximum directory search depth",
            },
        },
    ),
    Script(
        id="discover_runtime_model",
        filename="discover_runtime_model.sh",
        version="1.0.0",
        description="Detects whether EC2 instance uses hardened (PHP-FPM per site) or legacy model.",
        parameter_schema={
            "check_fpm": {
                "type": "bool",
                "required": False,
                "default": True,
                "description": "Check PHP-FPM pool configuration",
            },
        },
    ),
]


class ScriptRegistry:
    """In-memory script registry with auto-loading from scripts/ directory."""

    def __init__(self, scripts_dir: Optional[Path] = None) -> None:
        """Initialize the registry and load scripts."""
        self.scripts_dir = scripts_dir or _SCRIPTS_DIR
        self._scripts: Dict[str, Script] = {}
        self.reload_builtins()

    def reload_builtins(self) -> None:
        """Populate registry with builtin scripts and load content from scripts_dir."""
        self._scripts.clear()
        for builtin in BUILTIN_SCRIPTS:
            script_path = self.scripts_dir / builtin.filename
            content = ""
            if script_path.is_file():
                try:
                    content = script_path.read_text(encoding="utf-8")
                except Exception as e:
                    logger.warning("Failed to read script file %s: %s", script_path, e)

            # If file content is empty/missing, provide fallback minimal template
            if not content:
                content = (
                    f"#!/usr/bin/env bash\n"
                    f"# Built-in fallback template for {builtin.id} (v{builtin.version})\n"
                    f"set -euo pipefail\n"
                    f"echo 'Running {builtin.id} v{builtin.version}'\n"
                )

            sha256_hash = _compute_sha256(content)
            script = Script(
                id=builtin.id,
                filename=builtin.filename,
                version=builtin.version,
                parameter_schema=builtin.parameter_schema.copy(),
                sha256_hash=sha256_hash,
                content=content,
                description=builtin.description,
            )
            self._scripts[script.id] = script

    def get_script(self, script_id: str) -> Script:
        """Get a registered script by its unique ID.

        Args:
            script_id: Unique script identifier.

        Returns:
            The matching Script object.

        Raises:
            ScriptNotFoundError: If script_id is not registered.
        """
        if script_id not in self._scripts:
            raise ScriptNotFoundError(
                f"Script with ID '{script_id}' is not in the script registry. "
                f"Available scripts: {sorted(list(self._scripts.keys()))}"
            )
        return self._scripts[script_id]

    def register_script(self, script: Script, overwrite: bool = True) -> None:
        """Register a new script or update an existing one.

        Args:
            script: Script instance to register.
            overwrite: Whether to overwrite existing script with same ID.

        Raises:
            ScriptRegistryError: If overwrite is False and script ID exists.
        """
        if not overwrite and script.id in self._scripts:
            raise ScriptRegistryError(
                f"Script '{script.id}' already exists in the registry."
            )
        if script.content and not script.sha256_hash:
            script.sha256_hash = _compute_sha256(script.content)
        self._scripts[script.id] = script

    def list_scripts(self) -> List[Script]:
        """Return list of all registered scripts."""
        return list(self._scripts.values())


# Global default registry instance
_GLOBAL_REGISTRY = ScriptRegistry()


def get_script(script_id: str) -> Script:
    """Global lookup for a registered script by ID.

    Args:
        script_id: Unique script identifier.

    Returns:
        The matching Script instance.

    Raises:
        ScriptNotFoundError: If script_id is not registered.
    """
    return _GLOBAL_REGISTRY.get_script(script_id)


def register_script(script: Script, overwrite: bool = True) -> None:
    """Register a script in the global registry."""
    _GLOBAL_REGISTRY.register_script(script, overwrite=overwrite)


def list_scripts() -> List[Script]:
    """List all registered scripts in the global registry."""
    return _GLOBAL_REGISTRY.list_scripts()


def reset_registry() -> None:
    """Reset the global registry to default builtin state."""
    _GLOBAL_REGISTRY.reload_builtins()
