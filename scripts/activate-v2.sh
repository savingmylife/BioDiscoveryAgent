# Source from Bash to select the project Python and R kernelspec.
bda_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
if [[ ! -x "$bda_root/.runtime/python/bin/python" || ! -x "$bda_root/.runtime/r/bin/R" ]]; then
    echo "Set up .runtime/python and .runtime/r first (see docs/ENVIRONMENT.md)." >&2
    unset bda_root
    return 1
fi
source "$bda_root/.runtime/python/bin/activate"
export JUPYTER_PATH="$bda_root/.runtime/jupyter${JUPYTER_PATH:+:$JUPYTER_PATH}"
if [[ -z "${BDA_BWRAP:-}" && -x "$bda_root/.runtime/bin/bwrap" ]]; then
    export BDA_BWRAP="$bda_root/.runtime/bin/bwrap"
fi
unset bda_root
