# Third-party notices

BlissFlixx itself is distributed under the **GNU General Public License,
version 2**; the full text is in [`LICENSE`](LICENSE).

The application bundles or loads the assets below. Each remains under its own
license; the notices here are the ones those licenses require.

## Bundled

| Asset | Where | License |
|---|---|---|
| Bootstrap `modal.js` 3.3.4, `tooltip.js` 3.3.2 | `html/js/` | MIT, © 2011–2015 Twitter, Inc. |
| webui-popover 1.1.2 | `html/js/jquery.webui-popover.js`, `html/css/jquery.webui-popover.css` | MIT, © Sandy Duan |
| Riot 2.0.12 | `html/js/riot2.0.12.js` | MIT, © 2015 Muut Inc. and contributors |
| cache.js | `html/js/cache.js` | MIT, © 2007 Monsur Hossain |
| SinglePaged theme | `html/css/theme.css`, `html/css/layout.css` (derived) | MIT, © 2014 Tim O'Brien |
| Font Awesome 4.x glyphs | `html/img/icons/*.svg` (most of the set) | Font: SIL OFL 1.1; CSS: MIT; © Dave Gandy |
| Tabler Icons (`device-tv-old`) | `html/img/device-tv-old.svg` | MIT, © Paweł Kuna |
| Screenshots and icons | `html/img/*.png`, the remaining SVGs | GPL-2.0, part of this project |

The Font Awesome SVGs are glyphs derived from the Font Awesome 4.x font; the
icon set's `film-pack`, `tv-pack`, `tv-season` and `subtitles` images are
compositions made for this project from the same sources.

## Loaded from a CDN at runtime

The interface links these; they are not part of this repository.

| Asset | Address | License |
|---|---|---|
| Bootstrap 3.2.0 CSS | `maxcdn.bootstrapcdn.com` | MIT |
| Font Awesome 4.2.0 CSS | `maxcdn.bootstrapcdn.com` | Font: SIL OFL 1.1; CSS: MIT |
| jQuery 2.1.3 | `ajax.googleapis.com` | MIT |

## Not bundled

- **yt-dlp** (Unlicense) is a Python dependency; the Rotten Tomatoes fallback
  in `yt_dlp_plugins/` is original code written for this project against
  yt-dlp's extractor API.
- **libtorrent** (BSD-3-Clause) is the system `python3-libtorrent` package.
- **fonts-freefont-ttf** (GPL-3.0+ with the font exception) is installed by
  apt and used by VLC for subtitles; it is not distributed here.
- **The XNXX channel** (`bfch_xnxx`) is a separate repository with its own
  copyright and license (© 2015 Lexo, see its `license.txt`). It is not part of
  this distribution.

## MIT license

The MIT-licensed assets above are used under the following terms, with the
copyright holders named in the table:

```
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## SIL Open Font License 1.1

The Font Awesome glyphs are used under the SIL Open Font License, version 1.1:

```
Copyright (c) Dave Gandy, Font Awesome

This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
https://openfontlicense.org

-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership with
others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The fonts,
including any derivative works, can be bundled, embedded, redistributed and/or
sold with any software provided that any reserved names are not used by
derivative works. The fonts and derivatives, however, cannot be released
under any other type of license. The requirement for fonts to remain under
this license does not apply to any document created using the fonts or their
derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright Holder(s)
under this license and clearly marked as such. This may include source files,
build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting, or
substituting -- in part or in whole -- any of the components of the Original
Version, by changing formats or by porting the Font Software to a new
environment.

"Author" refers to any designer, engineer, programmer, technical writer or
other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining a copy
of the Font Software, to use, study, copy, merge, embed, modify, redistribute,
and sell modified and unmodified copies of the Font Software, subject to the
following conditions:

1) Neither the Font Software nor any of its individual components, in
Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy contains
the above copyright notice and this license. These can be included either as
stand-alone text files, human-readable headers or in the appropriate
machine-readable metadata fields within text or binary files as long as those
fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font Name(s)
unless explicit written permission is granted by the corresponding Copyright
Holder. This restriction only applies to the primary font name as presented to
the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any Modified
Version, except to acknowledge the contribution(s) of the Copyright Holder(s)
and the Author(s) or with their explicit written permission.

5) The Font Software, modified or unmodified, in part or in whole, must be
distributed entirely under this license, and must not be distributed under any
other license. The requirement for fonts to remain under this license does not
apply to any document created using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF COPYRIGHT, PATENT,
TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE COPYRIGHT HOLDER BE LIABLE FOR
ANY CLAIM, DAMAGES OR OTHER LIABILITY, INCLUDING ANY GENERAL, SPECIAL,
INDIRECT, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, WHETHER IN AN ACTION OF
CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF THE USE OR INABILITY TO USE
THE FONT SOFTWARE OR FROM OTHER DEALINGS IN THE FONT SOFTWARE.
```
