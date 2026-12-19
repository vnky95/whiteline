<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./src/whiteline/assets/logo-white.svg">
    <img src="./src/whiteline/assets/logo-black.svg" alt="Whiteline" width="112" height="112">
  </picture>
</div>

<h1 align="center">Whiteline</h1>

<p align="center"><strong>Run local models with llama.cpp and Ollama</strong></p>

Whiteline checks your local inference setup, measures performance, and helps you
run models with llama.cpp or connect to an existing Ollama service. Use the
command line or desktop app.

## What you need

- For llama.cpp: a local `.gguf` model and a llama.cpp build with `llama-server`
  and `llama-bench` from the same build. Whiteline does not download GGUF files.
- For Ollama: Ollama installed and running, with a model already installed in
  Ollama. Whiteline does not manage Ollama downloads or model storage.
- Python 3.10 or later for the CLI. Desktop bundles include their Python runtime.

### Download llama.cpp

Use the one-line installer for your operating system:

**Windows (PowerShell):**

```powershell
irm https://llama.app/install.ps1 | iex
```

**macOS and Linux:**

```sh
curl -LsSf https://llama.app/install.sh | sh
```

After installation, open a new terminal if needed, then confirm both
`llama-server` and `llama-bench` are available:

```sh
llama-server --version
llama-bench --version
```

For accelerator-specific builds, see the [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases).

## Option 1: Use the CLI

Install Whiteline from PyPI:

```sh
python -m pip install --upgrade whiteline
whiteline --help
```

On systems where Python is named `python3`, use `python3 -m pip`. Replace
`path/to/model.gguf` with the path to your model:

```sh
whiteline doctor "path/to/model.gguf"
whiteline optimize "path/to/model.gguf"
whiteline serve "path/to/model.gguf"
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) to use the local chat
page. OpenAI-compatible clients can use `http://127.0.0.1:8080/v1`. Press
**Ctrl+C** in the terminal to stop the llama.cpp server.
`doctor` checks the GGUF and llama.cpp setup. `optimize` measures a small set of
settings on your machine and saves the best result for that model. `serve` uses
the saved profile when available. To skip calibration, run `serve` directly.

### Use an existing Ollama model

Install Ollama with its official one-line installer:

**macOS and Linux:**

```sh
curl -fsSL https://ollama.com/install.sh | sh
```

**Windows (PowerShell):**

```powershell
irm https://ollama.com/install.ps1 | iex
```

For manual downloads and other platform options, see the [official Ollama
download page](https://ollama.com/download).

After installation, start Ollama and pull a model, for example:

```sh
ollama pull llama3.2
```

Whiteline connects to Ollama's local service and uses models already installed
there; the daemon and model storage remain managed by Ollama.

```sh
whiteline ollama doctor
whiteline ollama models
whiteline ollama benchmark llama3.2 --context 4096 --tokens 128 --repetitions 2
```

Use `--host http://127.0.0.1:11434` if Ollama listens on a different endpoint.
The benchmark reports Ollama's prompt/decode timing, first-output latency,
total time, and repeated-run spread. Calibration and llama.cpp launch settings
remain specific to the llama.cpp provider. Whiteline currently works with models
already installed in Ollama. To import a GGUF into Ollama, use
[Ollama's import guide](https://docs.ollama.com/import).

## Option 2: Use Whiteline Desktop

Download a platform build from the [Whiteline Releases](https://github.com/vnky95/whiteline/releases) page. Each release includes a Windows x64 installer, a macOS Apple Silicon ZIP, and a Linux x86_64 tarball. The first release will be published after the project bootstrap and CI checks are complete.
In the app, choose **llama.cpp** to select a GGUF, check setup, calibrate or
benchmark, and start a managed local server. Choose **Ollama** to refresh its
installed-model list, connect to the running service, and benchmark a selected
model. **Disconnect** only disconnects Whiteline; Ollama continues running.

The macOS preview is for Apple Silicon and is unsigned and not notarized. The Linux preview targets x86_64 and
may need GUI libraries supplied by your distribution. Desktop builds do not
include model weights. The llama.cpp workflow needs llama.cpp and a local GGUF;
the Ollama workflow needs Ollama and an installed model.

## License

MIT
