"""Picture worker: Hyper-SD SDXL (1 step, OpenVINO int8) with the TAESDXL tiny decoder, on the CPU.

It runs in its own environment (data/image-env, with openvino and optimum-intel) so those packages
can never clash with WESLA's own. WESLA starts it once, keeps it running while pictures are being
made, and sends one JSON request per line on stdin:
    {"prompt": "...", "seed": 7, "width": 768, "height": 768, "out": "C:/.../picture.png"}
It answers one JSON line on stdout: {"ok": true, "seconds": 9.8} or {"ok": false, "error": "..."}.

The model is the approach of FastSD CPU (github.com/rupeshs/fastsdcpu, MIT): the Hyper-SD 1-step LoRA
baked into SDXL, converted to OpenVINO and compressed to int8 (rupeshs/hyper-sd-sdxl-1-step-openvino-int8,
OpenRAIL++), decoded by TAESDXL (rupeshs/taesdxl-openvino), which is several times faster than the full VAE.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

MODELS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data" / "image-models"
BASE = MODELS / "hyper-sd-sdxl-1-step-openvino-int8"
TINY = MODELS / "taesdxl-openvino"
FAST = MODELS / "hyper-sd-sdxl-taesdxl"          # BASE with TINY's decoder, put together once


def assemble() -> Path:
    """A model folder that is the base model with the tiny decoder (hard links, so no extra disk)."""
    if (FAST / "vae_decoder" / "openvino_model.xml").exists() and (FAST / "unet" / "openvino_model.bin").exists():
        return FAST
    for item in BASE.rglob("*"):
        if item.is_dir() or item.parts[len(BASE.parts)] in {"vae_decoder", "vae_encoder"} or item.name.startswith("."):
            continue
        target = FAST / item.relative_to(BASE)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            try:
                os.link(item, target)
            except OSError:
                shutil.copy2(item, target)
    for item in (TINY / "vae_decoder").iterdir():
        target = FAST / "vae_decoder" / item.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copy2(item, target)
    return FAST


def load(width: int, height: int):
    from optimum.intel.openvino.modeling_diffusion import OVStableDiffusionXLPipeline
    folder = assemble() if (TINY / "vae_decoder").exists() else BASE
    cache = MODELS / "ov-cache"
    cache.mkdir(exist_ok=True)
    pipe = OVStableDiffusionXLPipeline.from_pretrained(folder, ov_config={"CACHE_DIR": str(cache)}, compile=False)
    # fixed picture size (fast kernels, cacheable) but a free batch: one step without guidance runs the UNet on 1, not 2
    pipe.reshape(batch_size=-1, height=height, width=width, num_images_per_prompt=1)
    pipe.compile()
    pipe.set_progress_bar_config(disable=True)
    return pipe


def main() -> None:
    pipe, size = None, None
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            job = json.loads(line)
            width, height = int(job.get("width", 768)), int(job.get("height", 768))
            started = time.monotonic()
            if pipe is None or size != (width, height):
                pipe, size = load(width, height), (width, height)
            import numpy as np
            picture = pipe(prompt=job["prompt"], width=width, height=height, num_inference_steps=1,
                           guidance_scale=1.0, generator=np.random.RandomState(int(job.get("seed", 0)))).images[0]
            picture.save(job["out"])
            print(json.dumps({"ok": True, "seconds": round(time.monotonic() - started, 1)}), flush=True)
        except Exception as error:                      # report it and keep serving
            print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"[:500]}), flush=True)


if __name__ == "__main__":
    main()
