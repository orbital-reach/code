# three.js, for the arm on TurboWarp's stage (D-050)

Copied unchanged from the npm package `three@0.147.0`, fetched from
`https://cdn.jsdelivr.net/npm/three@0.147.0/` on 2026-10-28, so the
station needs no internet. MIT licence: `LICENSE-three.js`.

| File | From | sha256 |
|---|---|---|
| `three.min.js` | `build/three.min.js` | `f34446bf875b5fb0dcd93819ffe1d9e182d46634ee855f5d904c6c4ac7cdbc95` |
| `ColladaLoader.js` | `examples/js/loaders/ColladaLoader.js` | `dadf486328a5d95f9bd09416b7810bd3a918bca58e384652d739aae21dd7b5a2` |
| `STLLoader.js` | `examples/js/loaders/STLLoader.js` | `cb2e8a38636a690685d583544f2e3375c2f0545c68cd2ab3dfab51cd17f902a9` |

**Why 0.147.0:** the last release that still ships the loaders as plain
scripts that add to a global `THREE` (`examples/js`). Later releases have
them only as ES modules, which an extension loaded as one script cannot
import without a bundler.

`block_bridge` serves these at `http://localhost:8000/vendor/<name>`, and
`arm_blocks.js` loads them in that order. Replacing one means the README's
table, and the 3D picture checked again (docs/block-coding.md s9).
