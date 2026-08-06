# data/input/

Place exactly one [FRET](https://github.com/NASA-SW-VnV/fret) JSON export
here - `./run.sh` picks it up automatically (or point `--input` at it
explicitly, or anywhere else).

Files placed here are never tracked by git (`.gitignore` excludes
`data/input/*.json`): these are typically the actual security requirement
documents this project is translating, not sample data to publish alongside
the code.

See the main [README](../../README.md#input-format) for the expected JSON
shape.
