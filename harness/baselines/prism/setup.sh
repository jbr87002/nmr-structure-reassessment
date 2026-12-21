#!/usr/bin/env bash
# Fetch PRISM (code at a fixed commit, released weights and data from Zenodo),
# check the downloads against their published MD5s and build a Python environment.
# Everything fetched goes in vendor/, which is not versioned.
set -euo pipefail
cd "$(dirname "$0")"

COMMIT=8a00fa9c747d3827d7c78dfc20e9883f4207766c
RECORD=23600371   # doi:10.5281/zenodo.23600371
# The data files are needed only for the training-data overlap check (overlap.py).
FILES="spec2mol_best.pt:85948ce1f8de24b32e2cf59bbf85ffea
train.csv:2eac39645f3ad417551a472e1f91c8df
val.csv:065a0cccd28d187a93eaae71621b62fb
test.csv:d4160b883b5e4078b1fdef60dc901a13
df_C_H_merged_NMR_unique.csv:79bd86a4021d3b3fecc5f5e973891f97"

mkdir -p vendor/zenodo
if [ ! -d vendor/PRISM ]; then
  git clone -q https://github.com/alhqlearn/PRISM.git vendor/PRISM
fi
git -C vendor/PRISM checkout -q "$COMMIT"

for entry in $FILES; do
  name=${entry%%:*}; md5=${entry##*:}
  path=vendor/zenodo/$name
  if [ ! -f "$path" ] || [ "$(md5 -q "$path" 2>/dev/null || md5sum "$path" | cut -d' ' -f1)" != "$md5" ]; then
    curl -sL -o "$path" "https://zenodo.org/api/records/$RECORD/files/$name/content"
  fi
  got=$(md5 -q "$path" 2>/dev/null || md5sum "$path" | cut -d' ' -f1)
  [ "$got" = "$md5" ] || { echo "MD5 mismatch for $name: $got" >&2; exit 1; }
done

# Vocabulary as released, plus placeholder shift-region files: the loader requires
# them, but shift regions are switched off in this checkpoint.
mkdir -p vendor/processed/vocab
cp vendor/PRISM/spect2mol/processed/df_C_H_merged_NMR_unique/vocab/*.json vendor/processed/vocab/
for n in h c; do
  echo '{"regions":[{"lower":-1000,"upper":1000,"label":"all"}]}' > vendor/processed/vocab/${n}_shift_regions.json
done

if [ ! -x .venv/bin/python ]; then
  uv venv -q --python 3.12 .venv
fi
uv pip install -q --python .venv/bin/python torch==2.10.0 rdkit==2024.9.6 numpy==1.26.4 \
  pandas==2.2.3 scipy==1.16.2 tqdm==4.67.1 pyyaml==6.0.3 selfies==2.2.0
echo "PRISM ready (commit $COMMIT, weights md5 verified)"
