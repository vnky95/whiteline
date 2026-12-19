"""Whiteline command-line interface."""
import argparse
from pathlib import Path
import json
import subprocess
import sys
from .gguf import inspect_gguf, check_draft
from .hardware import detect
from . import llamacpp, calibration
from .runtime import launch_plan


def main(argv=None):
    parser = argparse.ArgumentParser(prog="whiteline", description="Manage local inference with llama.cpp and Ollama")
    subs = parser.add_subparsers(dest="action", required=True)
    inspect = subs.add_parser("inspect", help="Read GGUF metadata")
    inspect.add_argument("model")
    subs.add_parser("hardware", help="Show host CPU and memory")
    doctor = subs.add_parser("doctor", help="Check llama.cpp executables, devices and a local GGUF")
    doctor.add_argument("model", nargs="?")
    doctor.add_argument("--server")
    doctor.add_argument("--bench")
    benchmark = subs.add_parser("benchmark", help="Compare streamed llama.cpp and Whiteline performance")
    benchmark.add_argument("model")
    benchmark.add_argument("--server")
    benchmark.add_argument("--profile-dir")
    benchmark.add_argument("--draft", type=Path)
    benchmark.add_argument("--context", type=int, default=4096)
    benchmark.add_argument("--workload", choices=("all", "chat", "code", "edit"), default="all")
    benchmark.add_argument("--tokens", type=int, default=128)
    benchmark.add_argument("--repetitions", type=int, default=2)
    benchmark.add_argument("--output", type=Path, help="Save JSON to a new file")
    ollama = subs.add_parser("ollama", help="Connect to a local Ollama service")
    ollama_subs = ollama.add_subparsers(dest="ollama_action", required=True)
    ollama_subs.add_parser("doctor", help="Check Ollama availability and installed models")
    ollama_subs.add_parser("models", help="List models already installed in Ollama")
    for ollama_action in ("doctor", "models"):
        ollama_subs.choices[ollama_action].add_argument("--host", default="http://127.0.0.1:11434")
    ollama_benchmark = ollama_subs.add_parser("benchmark", help="Measure an installed Ollama model")
    ollama_benchmark.add_argument("model")
    ollama_benchmark.add_argument("--host", default="http://127.0.0.1:11434")
    ollama_benchmark.add_argument("--context", type=int, default=4096)
    ollama_benchmark.add_argument("--tokens", type=int, default=128)
    ollama_benchmark.add_argument("--repetitions", type=int, default=2)
    ollama_benchmark.add_argument("--output", type=Path, help="Save JSON to a new file")
    dev = subs.add_parser("devices", help="List llama.cpp devices")
    dev.add_argument("--server")
    opt = subs.add_parser("optimize", help="Calibrate decode speed or prompt-processing threads")
    opt.add_argument("model")
    opt.add_argument("--server")
    opt.add_argument("--bench")
    opt.add_argument("--threads", help="Comma-separated CPU thread counts")
    opt.add_argument("--threads-batch", help="Compare comma-separated CPU prompt-processing thread counts")
    opt.add_argument("--context", type=int, help="Context size for prompt-processing calibration (default: 8192)")
    opt.add_argument("--no-gpu", action="store_true")
    opt.add_argument("--tokens", type=int, default=32)
    opt.add_argument("--repetitions", type=int, default=2)
    opt.add_argument("--profile-dir")
    for name in ("plan", "serve"):
        p = subs.add_parser(name, help="Show launch command" if name == "plan" else "Launch llama-server")
        p.add_argument("model")
        p.add_argument("--server", help="Path to llama-server")
        p.add_argument("--backend", choices=("auto", "cpu"))
        p.add_argument("--threads", type=int)
        p.add_argument("--threads-batch", type=int, help="CPU threads for prompt processing")
        p.add_argument("--context", type=int, default=8192)
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8080)
        p.add_argument("--profile-dir")
        p.add_argument("--adaptive", action="store_true", help="Route requests locally by workload")
        p.add_argument("--draft", type=Path, help="Local draft GGUF for adaptive code generation")
        p.add_argument("--no-profile", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "inspect":
            result = inspect_gguf(args.model)
        elif args.action == "hardware":
            result = detect()
        elif args.action == "doctor":
            from .doctor import run
            result = run(args.model, args.server, args.bench)
            print(json.dumps(result, indent=2))
            return 0 if result["ok"] else 1
        elif args.action == "benchmark":
            from .benchmark import run
            inspect_gguf(args.model)
            if args.output and (args.output.exists() or not args.output.parent.is_dir()):
                raise ValueError("--output needs a new file path in an existing directory")
            result = run(args.model, args.server, args.context, args.profile_dir, args.draft,
                         args.workload, args.tokens, args.repetitions,
                         lambda message: print(message, file=sys.stderr, flush=True))
            if args.output:
                with args.output.open("x", encoding="utf8") as report:
                    json.dump(result, report, indent=2)
                    report.write("\n")
        elif args.action == "ollama":
            from .ollama import OllamaProvider
            provider = OllamaProvider(args.host)
            if args.ollama_action == "doctor":
                result = provider.check()
            elif args.ollama_action == "models":
                result = {"models": provider.list_models()}
            else:
                if args.output and (args.output.exists() or not args.output.parent.is_dir()):
                    raise ValueError("--output needs a new file path in an existing directory")
                result = provider.benchmark(
                    args.model, context=args.context, tokens=args.tokens,
                    repetitions=args.repetitions,
                    progress=lambda message: print(message, file=sys.stderr, flush=True))
                if args.output:
                    with args.output.open("x", encoding="utf8") as report:
                        json.dump(result, report, indent=2)
                        report.write("\n")
        elif args.action == "devices":
            print(llamacpp.devices(args.server))
            return 0
        elif args.action == "optimize":
            inspect_gguf(args.model)
            threads = [int(n) for n in args.threads.split(",")] if args.threads else None
            if args.threads_batch is not None:
                from .benchmark import calibrate_batch
                if args.bench or args.profile_dir:
                    raise ValueError("Prompt-processing calibration uses llama-server and does not save a profile")
                if threads and len(threads) != 1:
                    raise ValueError("Use one --threads value for prompt-processing calibration")
                result = calibrate_batch(
                    args.model, args.server, threads[0] if threads else None,
                    [int(n) for n in args.threads_batch.split(",")],
                    8192 if args.context is None else args.context,
                    args.tokens, args.repetitions,
                    lambda s: print(s, file=sys.stderr, flush=True))
                print(json.dumps(result, indent=2))
                return 0
            if args.context is not None:
                raise ValueError("--context requires --threads-batch for optimize")
            path, profile = calibration.optimize(
                args.model, args.server, args.bench, threads, not args.no_gpu,
                args.tokens, args.repetitions, args.profile_dir,
                progress=lambda s: print(s, file=sys.stderr, flush=True))
            result = {"profile": str(path), "selected": profile["selected"],
                      "results": profile["results"], "failures": profile["failures"]}
        else:
            result = launch_plan(
                args.model, server=args.server, backend=args.backend, threads=args.threads,
                threads_batch=args.threads_batch, context=args.context, host=args.host,
                port=args.port, profile_dir=args.profile_dir, use_profile=not args.no_profile,
                progress=lambda message: print(message, file=sys.stderr),
            )
            cmd = result["argv"]
            profile_applied = result["profile_applied"]
            if args.draft and not args.adaptive:
                raise ValueError("--draft requires --adaptive")
            if args.adaptive:
                if args.host != "127.0.0.1":
                    raise ValueError("Adaptive mode requires --host 127.0.0.1")
                if args.draft:
                    check_draft(args.model, args.draft)
                if not profile_applied:
                    cmd.extend(["-np", "1"])
                cmd.extend(["-a", "whiteline-local"])
                key = {"model": calibration.stamp(args.model), "host": detect(),
                       "server": calibration.stamp(cmd[0]), "args": cmd[cmd.index("--port")+2:],
                       "context": args.context, "draft": calibration.stamp(args.draft) if args.draft else None}
                state = calibration.profile_path(key, args.profile_dir).with_suffix(".adaptive.json")
                if args.action == "serve":
                    from .gateway import serve
                    return serve(cmd, args.draft, state, args.port)
                print(json.dumps({"base_worker": cmd, "adaptive_state": str(state),
                                  "draft": str(args.draft) if args.draft else None,
                                  "profile_applied": profile_applied}, indent=2))
                return 0
            if args.action == "serve":
                return subprocess.call(cmd)
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"whiteline: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
