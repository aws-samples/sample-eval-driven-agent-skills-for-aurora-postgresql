# Third-party licenses

This repository's source is licensed **MIT No Attribution** (see `LICENSE`).

Some files are **not** covered by that license, because they are redistributed
third-party material whose own license imposes obligations MIT-0 waives. They are scoped out
below.

## `agenteats-app/public/map/nyc.pmtiles`

**U.S. Government work, public domain.** Built only from **U.S. Census Bureau TIGER/Line 2026**
files (<https://www2.census.gov/geo/tiger/TIGER2026/>), which are works of the U.S. Government
and are not subject to copyright. The Census Bureau asks for a credit, which the map shows:
`U.S. Census Bureau TIGER/Line`, set on the MapLibre source in
`agenteats-app/src/components/ops/nyc-basemap.tsx` and in the archive's own metadata. The archive
holds no OpenStreetMap, Natural Earth or other third-party data, so it needs no further notice.
The neighbourhood names the map draws over it (`agenteats-app/src/lib/map/neighborhoods.ts`) are
first-party: chosen by hand and positioned from the archive's own TIGER roads, with no position
from any external map or dataset.

It is built by `agenteats-app/scripts/build-map-tiles.sh` with tippecanoe v2.79.0 and GDAL 3.13.3;
the 29 source files and their SHA-256 sums are in `agenteats-app/scripts/map-tiles-sources.sha256`.
SHA-256 of the archive: `7312fb56026a22e41998b640d627eb8ee72f6958c3d30af01e0125161e8e7fbd`.
Provenance, coverage, format details, and checksums:
[`docs/map-assets.md`](docs/map-assets.md).

## `agenteats-app/public/map/fonts/**`

**SIL Open Font License 1.1** — <https://openfontlicense.org/>

MapLibre glyph packs (`.pbf`) derived from **Noto Sans** Regular, Medium, and
Italic. Copyright 2022 The Noto Project Authors
(<https://github.com/notofonts/latin-greek-cyrillic>). Redistribution is permitted with the
license notice, reproduced in full under *License texts* below. The OFL Reserved
Font Name clause applies to modified versions; these packs keep the original
family names because they are format conversions of the shipped font rather than
changes to its design.

## `agenteats-app/public/maplibre-gl-worker.mjs` · `agenteats-app/public/maplibre-gl-shared.mjs`

**BSD-3-Clause** — <https://github.com/maplibre/maplibre-gl-js/blob/main/LICENSE.txt>

Checked-in copies of the **MapLibre GL JS** 6.6.0 worker bundle, produced from
`node_modules` by `agenteats-app/scripts/copy-maplibre-worker.mjs` (which also
regenerates them on every `npm run dev` / `npm run build`). Redistribution is
permitted with the license and copyright notice. Each file carries a short
`@license` tag; the full notice is reproduced under *License texts* below.

## First-party generated imagery

`agenteats-app/public/food/`, `agenteats-app/public/people/` and `agenteats-app/public/og.jpg`
are **not third-party assets**. The dish photographs, customer avatars and share card were
generated for this project with the authoring platform's built-in AI image-generation pipeline
during the AgentEats build; no stock photography or other third-party imagery was used. They are
first-party content covered by the repository's MIT-0 license, recorded here so reviewers of a
public repository can see where its photorealistic imagery came from.

## Map markers

First-party, covered by the repository's MIT-0 license. The four marker images in
`agenteats-app/public/map/` (`customer-pin.png`, `restaurant-pin.png`, `courier-bike.png`,
`courier-car.png`) are rendered by `agenteats-app/scripts/brand/render-map-pins.mjs` from the SVG
drawings in `agenteats-app/scripts/brand/map-pins/`, written for AgentEats on 4 December 2026. They
replace four images that matched a third-party reference app byte for byte.

## Install-page illustrations

First-party, covered by the repository's MIT-0 license. The five SVGs under
`agenteats-app/public/pwa/install/assets/homescreen/` (`device-phone.svg`, `device-tablet.svg`,
`icon-more.svg`, `icon-share.svg`, `icon-add.svg`) and the page's stylesheet and markup
(`agenteats-app/public/pwa/install/styles.css`, `agenteats-app/scripts/install-page.html`) were
written for AgentEats on 4 December 2026, replacing an earlier set taken from an app builder's
install kit whose reuse terms were never confirmed. None of that kit remains. The two device
drawings show the first-party `agenteats-app/public/favicon.svg` icon; the glyphs are plain
geometric shapes.

The AgentEats home-screen icon, `agenteats-app/public/pwa/icon-180.png`,
is a raster export of the first-party `agenteats-app/public/favicon.svg`.

## Marks and icons

Not covered by MIT-0. Lab 101 (`agenteats-app/src/components/ops/lab-101.tsx`) shows it as
a card icon that names the product it stands for.

| File | Mark | Owner |
|---|---|---|
| `agenteats-app/public/brand/aurora-postgresql.svg` | The Amazon Aurora icon from the AWS Architecture Icons | Amazon.com, Inc. or its affiliates |

Amazon Aurora is a trademark of Amazon.com, Inc. or its
affiliates.

## Bundled runtime dependencies

Declared in `agenteats-app/package.json` and
installed from npm, not vendored here (except the MapLibre worker copies noted
above). Each package's license text ships in its own `node_modules` folder; `npm ls` and
`npm audit` do not reproduce license texts. The two most load-bearing for the map:

| Package | License | Full text in this file |
|---|---|---|
| `maplibre-gl` | BSD-3-Clause | Yes, under *License texts* |
| `pmtiles` 4.5.0 | BSD-3-Clause | Yes, under *License texts* |

The installed `pmtiles` 4.5.0 package declares `BSD-3-Clause` in its `package.json` and ships no
license file. Its text is taken from the upstream repository, `protomaps/PMTiles`, at commit
`3b10e67edb65c6b04549f74c0279cef8328d859c`, the `gitHead` the npm registry records for
`pmtiles@4.5.0` (`js/package.json` at that commit reads version 4.5.0): <https://raw.githubusercontent.com/protomaps/PMTiles/3b10e67edb65c6b04549f74c0279cef8328d859c/LICENSE>.
It is reproduced in full under *License texts*.

## Python dependencies

Installed with pip from PyPI at the pinned versions, not vendored here; each package's license
ships in its own distribution. Most are permissively licensed. These are not:

| Package | License | Pinned in |
|---|---|---|
| `psycopg`, `psycopg-binary` | LGPL-3.0-only | `constraints-reinvent-2026.txt` |
| `certifi` | MPL-2.0 | `agents/agentcore-runtime/requirements.txt`, `agents/agentcore-diagnostics/requirements.txt`, `constraints-reinvent-2026.txt`, `requirements-workshop.txt` |

The read-only guard (`mcp-server/aurora_pg_guardrails/allowlist.py`) parses SQL with `pgparse`
1.0.3, which the diagnostics Lambda and the Runtime image install, and the diagnostics package
that `deploy/own-account/deploy.py publish` builds includes it. The workshop used `pglast`
(GPL-3.0-or-later) until 4 December 2026 and no longer installs it. Every license below is
permissive, except the Bison parser skeleton's exception, which is a grant to distribute under
other terms. So none is in the table above. The compiled parser inside the `pgparse` wheel
statically links the components in the next table. Their notices were read from the `pgparse`
1.0.3 source distribution (SHA-256
`4f5e15f14d459d90cf38a4e594079db206f8e8c2dab8153f3700e9333d068af0`, checked against PyPI), and
each source file named is inside it. The full texts are under *License texts*. They are verbatim
apart from the comment markers of C files and four e-mail addresses in copyright lines, which
read `email address omitted` because the public-identity check refuses e-mail addresses.

| Component | License | Source file in the source distribution |
|---|---|---|
| `pgparse` | BSD-3-Clause | `LICENSE` (the wheel also carries it under `pgparse-1.0.3.dist-info/licenses/`) |
| libpg_query 17 | BSD-3-Clause | `libpg_query/LICENSE` |
| PostgreSQL source inside libpg_query | PostgreSQL License | `libpg_query/src/postgres/COPYRIGHT` |
| protobuf-c, vendored in libpg_query | BSD-2-Clause | `libpg_query/vendor/protobuf-c/protobuf-c.c` and `protobuf-c.h` (headers) |
| xxHash, vendored in libpg_query | BSD-2-Clause | `libpg_query/vendor/xxhash/xxhash.c` (header) |
| fasthash, in PostgreSQL's `hashfn_unstable.h` | MIT | `libpg_query/src/postgres/include/common/hashfn_unstable.h` |
| OpenBSD `strlcpy`, in PostgreSQL's port code | ISC-style permission notice | `libpg_query/src/postgres/src_port_strlcpy.c` |
| BSD `snprintf`, in PostgreSQL's port code | BSD-3-Clause | `libpg_query/src/postgres/src_port_snprintf.c` |
| NetBSD `qsort`, behind PostgreSQL's `sort_template.h` | BSD-3-Clause | `libpg_query/src/postgres/include/lib/sort_template.h` |
| Bison parser skeleton, in the generated SQL parser | GPL-2.0-or-later with the Bison special exception | `libpg_query/src/postgres/src_backend_parser_gram.c` |

The `pgparse` wheel holds only its own notice, so the diagnostics ZIP carries this file at its root
as `THIRD-PARTY-LICENSES.md` (`scripts/build-diagnostics-asset.sh`).

## Why this file exists

MIT-0 waives attribution, so it cannot be applied to material that requires it. This file
scopes the map glyphs, the MapLibre worker copies and the third-party marks out of MIT-0, so a
downstream user following the repository's own license is never in breach of theirs. The map
tiles are public-domain Census Bureau data and are listed here for provenance.

## License texts

### MapLibre GL JS 6.6.0

From `maplibre-gl/LICENSE.txt` in the installed package.

```text
Copyright (c) 2023, MapLibre contributors

All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

    * Redistributions of source code must retain the above copyright notice,
      this list of conditions and the following disclaimer.
    * Redistributions in binary form must reproduce the above copyright notice,
      this list of conditions and the following disclaimer in the documentation
      and/or other materials provided with the distribution.
    * Neither the name of MapLibre GL JS nor the names of its contributors
      may be used to endorse or promote products derived from this software
      without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.


-------------------------------------------------------------------------------

Contains code from mapbox-gl-js v1.13 and earlier

Version v1.13 of mapbox-gl-js and earlier are licensed under a BSD-3-Clause license

Copyright (c) 2020, Mapbox
Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice,
  this list of conditions and the following disclaimer.
* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.
* Neither the name of Mapbox GL JS nor the names of its contributors
  may be used to endorse or promote products derived from this software
  without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE,
EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.


-------------------------------------------------------------------------------

Contains code from glfx.js

Copyright (C) 2011 by Evan Wallace

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

--------------------------------------------------------------------------------

Contains a portion of d3-color https://github.com/d3/d3-color

Copyright 2010-2016 Mike Bostock
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.

* Neither the name of the author nor the names of contributors may be used to
  endorse or promote products derived from this software without specific prior
  written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### pmtiles 4.5.0

From `LICENSE` in `protomaps/PMTiles` at commit `3b10e67edb65c6b04549f74c0279cef8328d859c` (`pmtiles@4.5.0`'s npm `gitHead`).

```text
The below license (BSD-3) applies to the reference implementations in this repository.

The PMTiles specification itself is public domain, or CC0 where applicable.

Sample tilesets available in this repository are subject to their own license terms.

---

Copyright 2021 Protomaps LLC

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### SIL Open Font License 1.1, for the Noto Sans glyph packs

From `OFL.txt` in <https://github.com/notofonts/latin-greek-cyrillic>.

```text
Copyright 2022 The Noto Project Authors (https://github.com/notofonts/latin-greek-cyrillic)

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
https://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded,
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.
```

### pgparse 1.0.3

From `LICENSE` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (c) 2019-2025 Gavin M. Roy, AWeber
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

 * Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.
 * Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
 * Neither the name of the copyright holder nor the names of its contributors may
   be used to endorse or promote products derived from this software without
   specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED.
IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT,
INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING,
BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE
OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF
ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### libpg_query 17

From `libpg_query/LICENSE` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (c) 2015, Lukas Fittl <email address omitted>
Copyright (c) 2016-2023, Duboce Labs, Inc. (pganalyze) <email address omitted>
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
this list of conditions and the following disclaimer in the documentation
and/or other materials provided with the distribution.

* Neither the name of pg_query nor the names of its contributors may be used
to endorse or promote products derived from this software without specific
prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```

### PostgreSQL source inside libpg_query

From `libpg_query/src/postgres/COPYRIGHT` in the `pgparse` 1.0.3 source distribution.

```text
PostgreSQL Database Management System
(also known as Postgres, formerly known as Postgres95)

Portions Copyright (c) 1996-2025, PostgreSQL Global Development Group

Portions Copyright (c) 1994, The Regents of the University of California

Permission to use, copy, modify, and distribute this software and its
documentation for any purpose, without fee, and without a written agreement
is hereby granted, provided that the above copyright notice and this
paragraph and the following two paragraphs appear in all copies.

IN NO EVENT SHALL THE UNIVERSITY OF CALIFORNIA BE LIABLE TO ANY PARTY FOR
DIRECT, INDIRECT, SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, INCLUDING
LOST PROFITS, ARISING OUT OF THE USE OF THIS SOFTWARE AND ITS
DOCUMENTATION, EVEN IF THE UNIVERSITY OF CALIFORNIA HAS BEEN ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.

THE UNIVERSITY OF CALIFORNIA SPECIFICALLY DISCLAIMS ANY WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS FOR A PARTICULAR PURPOSE.  THE SOFTWARE PROVIDED HEREUNDER IS
ON AN "AS IS" BASIS, AND THE UNIVERSITY OF CALIFORNIA HAS NO OBLIGATIONS TO
PROVIDE MAINTENANCE, SUPPORT, UPDATES, ENHANCEMENTS, OR MODIFICATIONS.
```

### protobuf-c

From lines 2 to 27 of `libpg_query/vendor/protobuf-c/protobuf-c.c` in the `pgparse` 1.0.3 source
distribution. Line 2 of `libpg_query/vendor/protobuf-c/protobuf-c.h` carries the second copyright
line, and the rest of its header is the same text.

```text
Copyright (c) 2008-2015, Dave Benson and the protobuf-c authors.
Copyright (c) 2008-2018, Dave Benson and the protobuf-c authors.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

    * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.

    * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### xxHash

From lines 3 to 28 of `libpg_query/vendor/xxhash/xxhash.c` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (C) 2012-2020 Yann Collet

BSD 2-Clause License (https://www.opensource.org/licenses/bsd-license.php)

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
     notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
     copyright notice, this list of conditions and the following disclaimer
     in the documentation and/or other materials provided with the
     distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### fasthash (MIT), used by PostgreSQL's `hashfn_unstable.h`

From lines 25 to 47 of `libpg_query/src/postgres/include/common/hashfn_unstable.h` in the `pgparse` 1.0.3 source distribution.

```text
The MIT License

Copyright (C) 2012 Zilong Tan (email address omitted)

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use, copy,
modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS
BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN
ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### OpenBSD `strlcpy.c`, inside PostgreSQL's port code

From lines 26 to 38 of `libpg_query/src/postgres/src_port_strlcpy.c` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (c) 1998 Todd C. Miller <email address omitted>

Permission to use, copy, modify, and distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

### BSD `snprintf.c`, inside PostgreSQL's port code

From lines 30 to 57 of `libpg_query/src/postgres/src_port_snprintf.c` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (c) 1983, 1995, 1996 Eric P. Allman
Copyright (c) 1988, 1993
	The Regents of the University of California.  All rights reserved.
Portions Copyright (c) 1996-2024, PostgreSQL Global Development Group

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:
1. Redistributions of source code must retain the above copyright
	  notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright
	  notice, this list of conditions and the following disclaimer in the
	  documentation and/or other materials provided with the distribution.
3. Neither the name of the University nor the names of its contributors
	  may be used to endorse or promote products derived from this software
	  without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE REGENTS AND CONTRIBUTORS ``AS IS'' AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED.  IN NO EVENT SHALL THE REGENTS OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
SUCH DAMAGE.
```

### NetBSD `qsort`, behind PostgreSQL's `sort_template.h`

From lines 84 to 109 of `libpg_query/src/postgres/include/lib/sort_template.h` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (c) 1992, 1993
	  The Regents of the University of California.  All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:
1. Redistributions of source code must retain the above copyright
	  notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright
	  notice, this list of conditions and the following disclaimer in the
	  documentation and/or other materials provided with the distribution.
3. Neither the name of the University nor the names of its contributors
	  may be used to endorse or promote products derived from this software
	  without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE REGENTS AND CONTRIBUTORS ``AS IS'' AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED.  IN NO EVENT SHALL THE REGENTS OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
SUCH DAMAGE.
```

### Bison parser skeleton in the generated SQL parser

From lines 65 to 94 of `libpg_query/src/postgres/src_backend_parser_gram.c` in the `pgparse` 1.0.3 source distribution.

```text
Copyright (C) 1984, 1989, 1990, 2000, 2001, 2002, 2003, 2004, 2005, 2006
Free Software Foundation, Inc.

This program is free software; you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation; either version 2, or (at your option)
any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program; if not, write to the Free Software
Foundation, Inc., 51 Franklin Street, Fifth Floor,
Boston, MA 02110-1301, USA.

As a special exception, you may create a larger work that contains
part or all of the Bison parser skeleton and distribute that work
under terms of your choice, so long as that work isn't itself a
parser generator using the skeleton or a modified version thereof
as a parser skeleton.  Alternatively, if you modify or redistribute
the parser skeleton itself, you may (at your option) remove this
special exception, which will cause the skeleton and the resulting
Bison output files to be licensed under the GNU General Public
License without this special exception.

This special exception was added by the Free Software Foundation in
version 2.2 of Bison.
```
