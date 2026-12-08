"""Encrypted local storage, privacy controls, backups, and multi-project workspaces."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import base64
import hashlib
import hmac
import json
import os
import shutil
from typing import Any


@dataclass
class PrivacyConfig:
    """Controls external API access and sensitive metadata redaction."""

    offline_only: bool = False
    allowed_providers: list[str] = field(
        default_factory=lambda: ["semantic_scholar", "crossref", "openalex", "arxiv", "pubmed"]
    )
    redact_local_paths_on_export: bool = False
    strip_personal_notes_on_export: bool = False

    def is_provider_allowed(self, provider: str) -> bool:
        if self.offline_only:
            return False
        return provider.lower() in {p.lower() for p in self.allowed_providers}

    def sanitize_record_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        cleaned = dict(data)
        if self.redact_local_paths_on_export:
            cleaned["source_path"] = ""
            cleaned["organized_path"] = ""
        if self.strip_personal_notes_on_export:
            cleaned["notes"] = ""
        return cleaned

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PrivacyConfig:
        return cls(
            offline_only=bool(data.get("offline_only", False)),
            allowed_providers=list(
                data.get("allowed_providers", ["semantic_scholar", "crossref", "openalex", "arxiv", "pubmed"])
            ),
            redact_local_paths_on_export=bool(data.get("redact_local_paths_on_export", False)),
            strip_personal_notes_on_export=bool(data.get("strip_personal_notes_on_export", False)),
        )


def _derive_keys(passphrase: str, salt: bytes) -> tuple[bytes, bytes]:
    """Derive independent encryption and MAC keys via PBKDF2-HMAC-SHA256."""
    master = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 120_000, dklen=64)
    return master[:32], master[32:]


def _keystream_xor(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    """Pure-stdlib SHA-256 CTR mode stream cipher."""
    out = bytearray(len(data))
    counter = 0
    offset = 0
    while offset < len(data):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        chunk = data[offset : offset + 32]
        for i, b in enumerate(chunk):
            out[offset + i] = b ^ block[i]
        offset += len(chunk)
        counter += 1
    return bytes(out)


def encrypt_bytes(plaintext: bytes, passphrase: str) -> bytes:
    """Encrypt bytes with PBKDF2 + SHA-256-CTR + HMAC-SHA256 authentication."""
    if not passphrase:
        raise ValueError("Passphrase must not be empty")
    salt = os.urandom(16)
    nonce = os.urandom(16)
    enc_key, mac_key = _derive_keys(passphrase, salt)
    ciphertext = _keystream_xor(plaintext, enc_key, nonce)
    tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    envelope = {
        "format": "paperflow-enc-v1",
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
        "data": base64.b64encode(ciphertext).decode("ascii"),
    }
    return json.dumps(envelope, indent=2).encode("utf-8")


def decrypt_bytes(payload: bytes, passphrase: str) -> bytes:
    """Verify HMAC and decrypt PaperFlow encrypted payload."""
    envelope = json.loads(payload.decode("utf-8"))
    if envelope.get("format") != "paperflow-enc-v1":
        raise ValueError("Unsupported encrypted project format")
    salt = base64.b64decode(envelope["salt"])
    nonce = base64.b64decode(envelope["nonce"])
    tag = base64.b64decode(envelope["tag"])
    ciphertext = base64.b64decode(envelope["data"])
    enc_key, mac_key = _derive_keys(passphrase, salt)
    expected_tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Invalid passphrase or corrupted encrypted project")
    return _keystream_xor(ciphertext, enc_key, nonce)


class EncryptedProjectStore:
    """Read and write encrypted PaperFlow JSON project files."""

    @staticmethod
    def save_encrypted(data: dict[str, Any], path: str | Path, passphrase: str) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        out.write_bytes(encrypt_bytes(raw, passphrase))
        return out

    @staticmethod
    def load_encrypted(path: str | Path, passphrase: str) -> dict[str, Any]:
        raw = decrypt_bytes(Path(path).read_bytes(), passphrase)
        return json.loads(raw.decode("utf-8"))


class BackupManager:
    """Creates, lists, and restores timestamped backups of project files."""

    def __init__(self, backup_dir: str | Path = ".paperflow_backups", max_backups: int = 10) -> None:
        self.backup_dir = Path(backup_dir)
        self.max_backups = max_backups

    def create_backup(self, project_file: str | Path) -> Path:
        src = Path(project_file)
        if not src.exists():
            raise FileNotFoundError(f"Project file not found: {src}")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        dest = self.backup_dir / f"{src.stem}_{stamp}{src.suffix}"
        shutil.copy2(src, dest)
        self._prune(src.stem, src.suffix)
        return dest

    def _prune(self, stem: str, suffix: str) -> None:
        backups = sorted(self.backup_dir.glob(f"{stem}_*{suffix}"))
        while len(backups) > self.max_backups:
            oldest = backups.pop(0)
            oldest.unlink(missing_ok=True)

    def list_backups(self, project_stem: str = "") -> list[Path]:
        if not self.backup_dir.exists():
            return []
        pattern = f"{project_stem}_*" if project_stem else "*"
        return sorted(self.backup_dir.glob(pattern))

    def restore_backup(self, backup_path: str | Path, target_project_file: str | Path) -> Path:
        src = Path(backup_path)
        dst = Path(target_project_file)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return dst


class WorkspaceManager:
    """Manages multiple named PaperFlow project workspaces."""

    def __init__(self, registry_file: str | Path = ".paperflow_workspaces.json") -> None:
        self.registry_file = Path(registry_file)
        self.workspaces: dict[str, str] = {}
        self.active_workspace: str = ""
        if self.registry_file.exists():
            self.load()

    def load(self) -> None:
        data = json.loads(self.registry_file.read_text(encoding="utf-8"))
        self.workspaces = dict(data.get("workspaces", {}))
        self.active_workspace = data.get("active_workspace", "")

    def save(self) -> Path:
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "active_workspace": self.active_workspace,
            "workspaces": self.workspaces,
        }
        self.registry_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self.registry_file

    def register_workspace(self, name: str, project_path: str | Path, set_active: bool = True) -> Path:
        resolved = str(Path(project_path).resolve())
        self.workspaces[name] = resolved
        if set_active or not self.active_workspace:
            self.active_workspace = name
        self.save()
        return Path(resolved)

    def switch_workspace(self, name: str) -> Path:
        if name not in self.workspaces:
            raise KeyError(f"Workspace '{name}' is not registered")
        self.active_workspace = name
        self.save()
        return Path(self.workspaces[name])

    def export_bundle(self, project_file: str | Path, export_path: str | Path, privacy: PrivacyConfig | None = None) -> Path:
        """Export a portable JSON bundle applying optional PrivacyConfig redactions."""
        data = json.loads(Path(project_file).read_text(encoding="utf-8"))
        if privacy is not None:
            data["papers"] = [privacy.sanitize_record_dict(p) for p in data.get("papers", [])]
        out = Path(export_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return out

    def import_bundle(self, bundle_path: str | Path, target_project_file: str | Path) -> Path:
        """Import a portable PaperFlow JSON bundle to target_project_file."""
        data = json.loads(Path(bundle_path).read_text(encoding="utf-8"))
        if "papers" not in data:
            raise ValueError("Invalid PaperFlow bundle: missing 'papers' key")
        dst = Path(target_project_file)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return dst
