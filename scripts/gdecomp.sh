#!/bin/zsh
# Decompilazione su richiesta con Ghidra headless sull'ELF del firmware (blocchi A e B).
#
#   scripts/gdecomp.sh init                      # una volta: crea il progetto, analizza, applica i nomi (lungo)
#   scripts/gdecomp.sh names                     # riapplica scripts/ghidra/names.tsv
#   scripts/gdecomp.sh [-a] OUT indirizzo|nome...  # pseudo-C in OUT (-a = anche assembly)
#
# Variabili: GHIDRA_INSTALL_DIR (default ~/Downloads/ghidra_12.2_PUBLIC), RS7K_GPROJ (default ~/Ghidra/RS7000_ELF).
# Il progetto non va tenuto aperto nella GUI di Ghidra mentre si usa questo script (lock).
set -e
ROOT=${0:A:h:h}
GH=${GHIDRA_INSTALL_DIR:-$HOME/Downloads/ghidra_12.2_PUBLIC}
PROJ=${RS7K_GPROJ:-$HOME/Ghidra/RS7000_ELF}
ELF=$ROOT/Firmware/rs7000_os122.elf
PGM=$ROOT/Firmware/0532OS_.PGM
SP=$ROOT/scripts/ghidra
HL=(
  "$GH/support/analyzeHeadless" "${PROJ:h}" "${PROJ:t}"
)
log=$(mktemp -t gdecomp)
trap 'rm -f $log' EXIT

case "$1" in
  init)
    [[ -f $ELF ]] || python3 -I "$ROOT/scripts/pgm2elf.py" "$PGM" "$ELF"
    mkdir -p "${PROJ:h}"
    "${HL[@]}" -import "$ELF" -overwrite -scriptPath "$SP" -postScript ApplyNames.java "$SP/names.tsv" >"$log" 2>&1 \
      || { tail -30 "$log"; exit 1; }
    grep -E "Nomi applicati|Import succeeded|ERROR" "$log" || true
    ;;
  names)
    "${HL[@]}" -process rs7000_os122.elf -noanalysis -scriptPath "$SP" -postScript ApplyNames.java "$SP/names.tsv" \
      >"$log" 2>&1 || { tail -30 "$log"; exit 1; }
    grep -E "Nomi applicati|ERROR" "$log" || true
    ;;
  *)
    asm=no
    if [[ $1 == -a ]]; then asm=si; shift; fi
    (( $# >= 2 )) || { sed -n '2,9p' "$0"; exit 2; }
    out=${1:A}; shift
    "${HL[@]}" -process rs7000_os122.elf -noanalysis -scriptPath "$SP" -postScript Decomp.java "$out" $asm "$@" \
      >"$log" 2>&1 || { tail -30 "$log"; exit 1; }
    grep -q "Scritto" "$log" && echo "scritto $out" || { tail -30 "$log"; exit 1; }
    ;;
esac
