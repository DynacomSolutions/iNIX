# iNIX brand assets

All files here come from `scripts/brand/make_brand.py`. Do not edit them by hand. Change the geometry or colours in the script, then run:

```sh
python3 scripts/brand/make_brand.py --render   # needs resvg and ImageMagick (magick)
```

| File | Use |
| --- | --- |
| `inix-icon.svg` | Master app icon (1024 canvas). README, app stores, large tiles. |
| `inix-icon-small.svg` | Favicon variant: flat tile, larger glyphs. Use at 48 px and below. The repository root `favicon.svg` is a copy. |
| `png/inix-icon-N.png` | Icon at N px. 64 px and up come from the master; 48, 32 and 16 come from the small variant. |
| `favicon.ico` | 16, 32 and 48 px for browsers that do not read SVG favicons. |
| `inix-wordmark.svg` | Wordmark for light grounds. |
| `inix-wordmark-reversed.svg` | Wordmark for dark grounds. |
| `inix-social.png` | 1280 × 640 repository social preview and Open Graph image. |

## Design

The mark is an "iX" monogram on a navy tile. The white stem has an action-red diamond dot. The X has a white front stroke and an illustration-blue back stroke, with a transparent cut where they cross. The X stands for the *nix platforms that iNIX builds Apple apps on.

Colours come from the Dynacom system (`DynacomSolutions/branding`, `DESIGN.md`):

| Part | Token | Value |
| --- | --- | --- |
| Tile | `band-bg-deep`, lighter towards the top corner | `#16213a` to `#04080f` |
| Glyphs | `band-ink` | `#ffffff` to `#d6e0f2` (wordmark: `#eaf0fb` or `#0d1526`) |
| Dot | `cta-from` to `cta-to` | `#f0525a` to `#cc2b31` |
| Back stroke | `brand-light` to `brand-mid` | `#5a8fd4` to `#2d65a8` |

The iNIX mark is a product icon. It does not use or rebuild the Dynacom four-quadrant mark. Every shape is a polygon, so the assets need no font.
