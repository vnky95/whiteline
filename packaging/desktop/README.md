# Whiteline Desktop bundles

The GitHub Actions workflow builds native desktop bundles for macOS Apple Silicon and Linux x86_64, and a Windows x64 installer. CI artifacts are available from successful workflow runs; published downloads will be linked from the Whiteline GitHub Releases page.

Bundles include the Python and Qt application runtime, but not llama.cpp, Ollama, or model weights. The llama.cpp workflow requires a local `.gguf` and a llama.cpp build that provides `llama-server` and `llama-bench`. The Ollama workflow connects to an existing local Ollama service and uses models already installed there.

The macOS bundle is unsigned and not notarized. Linux users may need GUI libraries supplied by their distribution. Linux bundles are installed for the current user under `~/.local` using the included `install.sh`.
