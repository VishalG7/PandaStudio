"""
Offline Song Generator Worker using ComfyUI + ACE-Step 1.5 models.
Invoked by server.py using ComfyUI's standalone-env Python interpreter.
"""

import argparse
import json
import os
import random
import sys
import traceback
import wave
from pathlib import Path


def write_progress(progress_file, status, percent, stage, detail="", **extra):
    if not progress_file:
        return
    payload = {
        "status": status,
        "percent": int(percent),
        "stage": stage,
        "detail": detail,
        **extra,
    }
    try:
        tmp = Path(progress_file).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(progress_file)
    except Exception:
        pass


def save_audio_tensor(waveform, sample_rate, output_path):
    """Save waveform tensor [batch, channels, samples] or [channels, samples] as MP3 or WAV."""
    import numpy as np

    if hasattr(waveform, "detach"):
        audio = waveform.detach().cpu().float()
    else:
        audio = waveform

    if audio.ndim == 3:
        audio = audio[0]
    if audio.ndim == 1:
        audio = audio.unsqueeze(0)

    # Clamp to [-1, 1]
    audio = audio.clamp(-1.0, 1.0)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Try PyAV (av) or ffmpeg for MP3 output if requested
    if out.suffix.lower() == ".mp3":
        try:
            import av
            pcm = audio.numpy()
            if pcm.shape[0] == 1:
                layout = "mono"
            else:
                layout = "stereo"
                pcm = pcm[:2]

            with av.open(str(out), mode="w", format="mp3") as container:
                stream = container.add_stream("libmp3lame", rate=int(sample_rate))
                stream.layout = layout
                stream.bit_rate = 192000
                frame_size = 1152
                total_samples = pcm.shape[1]
                for start in range(0, total_samples, frame_size):
                    chunk = pcm[:, start:start + frame_size]
                    frame = av.AudioFrame.from_ndarray(
                        np.ascontiguousarray(chunk, dtype=np.float32),
                        format="fltp",
                        layout=layout,
                    )
                    frame.sample_rate = int(sample_rate)
                    for packet in stream.encode(frame):
                        container.mux(packet)
                for packet in stream.encode(None):
                    container.mux(packet)
            return str(out)
        except Exception as mp3_err:
            print(f"[SongWorker] MP3 encode via av failed ({mp3_err}), falling back to WAV")
            out = out.with_suffix(".wav")

    # Save as 16-bit PCM WAV
    pcm_np = (audio.numpy().T * 32767.0).clip(-32768, 32767).astype(np.int16)
    channels = pcm_np.shape[1] if pcm_np.ndim > 1 else 1
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm_np.tobytes())
    return str(out)


def main():
    parser = argparse.ArgumentParser(description="ACE-Step 1.5 Offline Song Worker")
    parser.add_argument("--comfy-root", required=True)
    parser.add_argument("--models-dir", required=True)
    parser.add_argument("--job-file", required=True)
    parser.add_argument("--progress-file", default="")
    args = parser.parse_args()

    job = json.loads(Path(args.job_file).read_text(encoding="utf-8"))
    comfy_root = str(Path(args.comfy_root).resolve())
    models_dir = Path(args.models_dir).resolve()

    if comfy_root not in sys.path:
        sys.path.insert(0, comfy_root)
    os.chdir(comfy_root)

    try:
        write_progress(args.progress_file, "running", 5, "Initializing ComfyUI engine...")

        import folder_paths
        for sub in ("diffusion_models", "text_encoders", "clip", "vae", "checkpoints"):
            p = models_dir / sub
            if p.exists():
                folder_paths.add_model_folder_path(sub, str(p))
        # Also map text_encoders into clip folder_paths for DualCLIPLoader
        te_dir = models_dir / "text_encoders"
        if te_dir.exists():
            folder_paths.add_model_folder_path("clip", str(te_dir))

        import torch
        import nodes
        import comfy.utils
        from comfy_extras.nodes_ace import TextEncodeAceStepAudio15, EmptyAceStep15LatentAudio
        from comfy_extras.nodes_audio import VAEDecodeAudio

        model_choice = job.get("model") or "turbo"
        unet_name = (
            "acestep_v1.5_xl_sft_bf16.safetensors"
            if model_choice == "sft"
            else "acestep_v1.5_xl_turbo_bf16.safetensors"
        )
        steps = int(job.get("steps") or (28 if model_choice == "sft" else 8))
        cfg = float(job.get("cfg") or (3.5 if model_choice == "sft" else 1.0))
        seed = int(job.get("seed") or 0)
        if seed <= 0:
            seed = random.randint(1, 2**31 - 1)

        tags = str(job.get("tags") or "pop, upbeat, melodic").strip()
        lyrics = str(job.get("lyrics") or "[Instrumental]").strip()
        duration = float(job.get("duration") or 30.0)
        bpm = int(job.get("bpm") or 120)
        language = str(job.get("language") or "en")
        keyscale = str(job.get("keyscale") or "C major")
        timesignature = str(job.get("timesignature") or "4")
        generate_audio_codes = bool(job.get("generateAudioCodes", True))

        with torch.inference_mode():
            write_progress(args.progress_file, "running", 15, "Loading ACE-Step 1.5 diffusion model...", unet_name)
            unet_loader = nodes.UNETLoader()
            (model,) = unet_loader.load_unet(unet_name, "default")

            write_progress(args.progress_file, "running", 30, "Loading Qwen text encoders (0.6B + 4B)...")
            clip_loader = nodes.DualCLIPLoader()
            (clip,) = clip_loader.load_clip(
                "qwen_0.6b_ace15.safetensors",
                "qwen_4b_ace15.safetensors",
                "ace",
            )

            write_progress(args.progress_file, "running", 40, "Loading ACE-Step 1.5 Audio VAE...")
            vae_loader = nodes.VAELoader()
            (vae,) = vae_loader.load_vae("ace_1.5_vae.safetensors")

            write_progress(args.progress_file, "running", 50, "Encoding lyrics & musical style...")
            (positive,) = TextEncodeAceStepAudio15.execute(
                clip=clip,
                tags=tags,
                lyrics=lyrics,
                seed=seed,
                bpm=bpm,
                duration=duration,
                timesignature=timesignature,
                language=language,
                keyscale=keyscale,
                generate_audio_codes=generate_audio_codes,
                cfg_scale=2.0,
                temperature=0.85,
                top_p=0.9,
                top_k=0,
                min_p=0.0,
            )
            (negative,) = nodes.ConditioningZeroOut().zero_out(positive)
            (latent_audio,) = EmptyAceStep15LatentAudio.execute(seconds=duration, batch_size=1)

            write_progress(args.progress_file, "running", 55, f"Generating song ({steps} steps)...", f"{duration:.0f}s • {bpm} BPM")

            # Hook ComfyUI progress bar to update our progress JSON during KSampler
            orig_progress = comfy.utils.PROGRESS_BAR_HOOK

            def _hook(value, total, preview_image=None, **kwargs):
                if total and total > 0:
                    pct = 55 + int(35 * (value / total))
                    write_progress(
                        args.progress_file,
                        "running",
                        min(90, pct),
                        f"Synthesizing audio... (step {value}/{total})",
                        f"{model_choice.upper()} • {duration:.0f}s",
                    )
                if orig_progress:
                    try:
                        orig_progress(value, total, preview_image, **kwargs)
                    except TypeError:
                        orig_progress(value, total, preview_image)

            comfy.utils.set_progress_bar_global_hook(_hook)
            try:
                (sampled_latent,) = nodes.common_ksampler(
                    model=model,
                    seed=seed,
                    steps=steps,
                    cfg=cfg,
                    sampler_name="euler",
                    scheduler="simple",
                    positive=positive,
                    negative=negative,
                    latent=latent_audio,
                    denoise=1.0,
                )
            finally:
                comfy.utils.set_progress_bar_global_hook(orig_progress)

            write_progress(args.progress_file, "running", 92, "Decoding audio waveform...")
            (decoded_audio,) = VAEDecodeAudio.execute(samples=sampled_latent, vae=vae)

        write_progress(args.progress_file, "running", 96, "Encoding & saving audio file...")
        actual_path = save_audio_tensor(
            decoded_audio["waveform"],
            decoded_audio["sample_rate"],
            job["outputPath"],
        )

        # Save metadata JSON sidecar
        actual_file = Path(actual_path)
        meta = {
            "filename": actual_file.name,
            "title": job.get("title") or actual_file.stem,
            "tags": tags,
            "lyrics": lyrics,
            "duration": duration,
            "bpm": bpm,
            "language": language,
            "keyscale": keyscale,
            "model": model_choice,
            "steps": steps,
            "cfg": cfg,
            "seed": seed,
            "createdAt": job.get("createdAt"),
        }
        actual_file.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        write_progress(
            args.progress_file,
            "done",
            100,
            "Song generated successfully!",
            actual_file.name,
            filename=actual_file.name,
            url=f"/songs/{actual_file.name}",
            size=actual_file.stat().st_size,
            meta=meta,
        )
    except Exception as e:
        traceback.print_exc()
        write_progress(args.progress_file, "error", 0, "Song generation failed", str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
