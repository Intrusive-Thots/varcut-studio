#!/usr/bin/env python3
"""Interactive .env & API Key Acquisition Wizard for VarCut Studio.

Creates `.env` (monorepo root) and `apps/web/.env.local`, guides the user to
obtain each cloud or Hugging Face key, and validates each key with a lightweight
live HTTP request before writing.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def write_env_from_template(template_path: Path, out_path: Path, updates: dict[str, str]) -> None:
    lines = template_path.read_text().splitlines() if template_path.exists() else []
    seen: set[str] = set()
    rendered: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in updates:
                rendered.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        rendered.append(raw)
    for k, v in updates.items():
        if k not in seen:
            rendered.append(f"{k}={v}")
    out_path.write_text("\n".join(rendered) + "\n")


def _http_probe(url: str, headers: dict[str, str] | None = None, timeout: float = 8.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(256).decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", errors="ignore")[:200]
    except Exception as exc:
        return 0, str(exc)


def validate_fal_key(key: str) -> tuple[bool, str]:
    status, body = _http_probe(
        "https://queue.fal.run/fal-ai/kling-video/o1/video-to-video/edit/requests/00000000-0000-0000-0000-000000000000/status",
        headers={"Authorization": f"Key {key}"},
    )
    if status in (200, 400, 404, 422):
        return True, f"FAL_KEY accepted (HTTP {status})"
    if status in (401, 403):
        return False, f"FAL_KEY rejected (HTTP {status})"
    return False, f"Could not reach fal.ai ({status}: {body})"


def validate_gemini_key(key: str) -> tuple[bool, str]:
    status, body = _http_probe(
        f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=1&key={key}",
    )
    if status == 200:
        return True, "GEMINI_API_KEY verified"
    if status in (400, 401, 403):
        return False, f"GEMINI_API_KEY invalid (HTTP {status})"
    return False, f"Could not verify Gemini key ({status}: {body})"


def validate_elevenlabs_key(key: str) -> tuple[bool, str]:
    status, body = _http_probe(
        "https://api.elevenlabs.io/v1/user",
        headers={"xi-api-key": key},
    )
    if status == 200:
        return True, "ELEVENLABS_API_KEY verified"
    if status in (401, 403):
        return False, f"ELEVENLABS_API_KEY rejected (HTTP {status})"
    return False, f"Could not verify ElevenLabs key ({status}: {body})"


def validate_runway_key(key: str) -> tuple[bool, str]:
    status, body = _http_probe(
        "https://api.dev.runwayml.com/v1/tasks/00000000-0000-0000-0000-000000000000",
        headers={"Authorization": f"Bearer {key}", "X-Runway-Version": "2024-11-06"},
    )
    if status in (200, 400, 404, 422):
        return True, f"RUNWAY_API_SECRET accepted (HTTP {status})"
    if status in (401, 403):
        return False, f"RUNWAY_API_SECRET rejected (HTTP {status})"
    return False, f"Could not verify Runway key ({status}: {body})"


def validate_hf_token(token: str) -> tuple[bool, str]:
    status, body = _http_probe(
        "https://huggingface.co/api/whoami-v2",
        headers={"Authorization": f"Bearer {token}"},
    )
    if status == 200:
        try:
            user = json.loads(body).get("name", "user")
            return True, f"HF_TOKEN verified (@{user})"
        except Exception:
            return True, "HF_TOKEN verified"
    if status in (401, 403):
        return False, f"HF_TOKEN rejected (HTTP {status})"
    return False, f"Could not verify HF token ({status}: {body})"


def prompt_key(
    env_var: str,
    title: str,
    url: str,
    validator,
    existing: str,
    optional: bool = True,
) -> str:
    print(f"\n[{env_var}] {title}")
    print(f"  Get your key at: {url}")
    if existing:
        print(f"  Existing value detected (length {len(existing)}). Press Enter to keep, '-' to clear.")
    else:
        suffix = " (optional, press Enter to skip)" if optional else ""
        print(f"  Paste key below{suffix}:")

    while True:
        entered = getpass.getpass(f"  {env_var}> ").strip()
        if entered == "-":
            return ""
        candidate = entered or existing
        if not candidate:
            return ""
        ok, msg = validator(candidate)
        if ok:
            print(f"  [OK] {msg}")
            return candidate
        print(f"  [WARN] {msg}")
        choice = input("  Save anyway? [y/N/retry]: ").strip().lower()
        if choice == "y":
            return candidate
        if choice == "n":
            return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure VarCut Studio .env and API keys")
    parser.add_argument("--non-interactive", action="store_true", help="Write defaults without prompting")
    parser.add_argument("--mode", choices=["hybrid", "free_local", "optimal_cloud"], default="hybrid")
    parser.add_argument("--env-path", type=Path, default=ROOT_DIR / ".env")
    parser.add_argument("--web-env-path", type=Path, default=ROOT_DIR / "apps" / "web" / ".env.local")
    args = parser.parse_args()

    template = ROOT_DIR / ".env.example"
    current = parse_env_file(args.env_path)
    updates = dict(current)

    if args.non_interactive:
        updates["VARCUT_MODE"] = args.mode
    else:
        print("=================================================================")
        print(" VarCut Studio — Provider Mode & API Key Wizard")
        print("=================================================================")
        print("Select your runtime mode:")
        print("  1) Free Local    (ComfyUI + Wan 2.2 + SAM 2.1 + Qwen2.5-VL + Kokoro)")
        print("  2) Optimal Cloud (fal.ai Kling O1 + Gemini 2.5 + ElevenLabs / Runway)")
        print("  3) Hybrid        (Both — clean UI toggle, cloud speed + local fallback)")
        raw_choice = input("Choice [3]: ").strip() or "3"
        mode_map = {"1": "free_local", "2": "optimal_cloud", "3": "hybrid"}
        mode = mode_map.get(raw_choice, "hybrid")
        updates["VARCUT_MODE"] = mode

        if mode in {"optimal_cloud", "hybrid"}:
            updates["FAL_KEY"] = prompt_key(
                "FAL_KEY",
                "fal.ai Video-to-Video Edit (Kling O1)",
                "https://fal.ai/dashboard/keys",
                validate_fal_key,
                current.get("FAL_KEY", ""),
                optional=(mode == "hybrid"),
            )
            updates["GEMINI_API_KEY"] = prompt_key(
                "GEMINI_API_KEY",
                "Gemini 2.5 Flash (Fast Cloud Variable Discovery)",
                "https://aistudio.google.com/apikey",
                validate_gemini_key,
                current.get("GEMINI_API_KEY", ""),
                optional=(mode == "hybrid"),
            )
            updates["ELEVENLABS_API_KEY"] = prompt_key(
                "ELEVENLABS_API_KEY",
                "ElevenLabs Audio Studio (Optional Cloud TTS)",
                "https://elevenlabs.io/app/settings/api-keys",
                validate_elevenlabs_key,
                current.get("ELEVENLABS_API_KEY", ""),
                optional=True,
            )
            updates["RUNWAY_API_SECRET"] = prompt_key(
                "RUNWAY_API_SECRET",
                "Runway Aleph 2.0 (Optional Cloud Video Fallback)",
                "https://dev.runwayml.com/",
                validate_runway_key,
                current.get("RUNWAY_API_SECRET", ""),
                optional=True,
            )
        if mode in {"free_local", "hybrid"}:
            updates["HF_TOKEN"] = prompt_key(
                "HF_TOKEN",
                "Hugging Face Token (Optional, only for gated checkpoints)",
                "https://huggingface.co/settings/tokens",
                validate_hf_token,
                current.get("HF_TOKEN", ""),
                optional=True,
            )
            if mode == "free_local":
                for paid in ("FAL_KEY", "GEMINI_API_KEY", "ELEVENLABS_API_KEY", "RUNWAY_API_SECRET"):
                    updates.setdefault(paid, "")

    write_env_from_template(template, args.env_path, updates)

    worker_url = updates.get("NEXT_PUBLIC_WORKER_URL", "/worker")
    internal_url = updates.get("WORKER_INTERNAL_URL", "http://127.0.0.1:8000")
    args.web_env_path.parent.mkdir(parents=True, exist_ok=True)
    args.web_env_path.write_text(
        f"NEXT_PUBLIC_WORKER_URL={worker_url}\nWORKER_INTERNAL_URL={internal_url}\n"
    )

    print(f"Wrote {args.env_path} (mode={updates['VARCUT_MODE']}) and {args.web_env_path}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
