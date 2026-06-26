#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
COMMAND_NAME="yamusic-download"
TARGET="${BIN_DIR}/${COMMAND_NAME}"

mkdir -p "$BIN_DIR"

cat > "$TARGET" <<EOF
#!/usr/bin/env bash
set -euo pipefail

cd "$PROJECT_DIR"
exec uv run yamusic-download "\$@"
EOF

chmod 0755 "$TARGET"

case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *)
    printf 'Installed %s, but %s is not in PATH.\n' "$TARGET" "$BIN_DIR" >&2
    printf 'Add this to your shell config:\n' >&2
    printf '  export PATH="$HOME/.local/bin:$PATH"\n' >&2
    exit 0
    ;;
esac

printf 'Installed: %s\n' "$TARGET"
printf 'Try: %s --help\n' "$COMMAND_NAME"
