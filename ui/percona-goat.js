/*!
 * PERCONA G.O.A.T. — drop-in animated mascot for HTML tools                                   percona-goat.js v1.0.0
 * ==================================================================================================================
 * One self-contained file: art (cut from the official Percona goat photos in the Percona Marketing Hub plugin),
 * puppet rig, animation engine, styles and rules. No network, no libraries, no build step.
 *
 * ── FOR CLAUDE: HOW TO ADD THIS GOAT TO A TOOL ─────────────────────────────────────────────────────────────────────
 *  1. Paste this ENTIRE file, unchanged, into one script tag just before the end of the tool's body
 *     (or ship it beside the page and load it with src). Never edit, trim or re-encode it.
 *  2. Start it once the page's content exists, pointing it at the elements whose top edges are his floor:
 *         PerconaGoat.init({ surfaces: '.card' });
 *     or with no code at all: put data-surfaces=".card" on the script tag that holds or loads this file
 *     or set  window.PERCONA_GOAT = { surfaces: '.card' }  before this script.
 *  3. Pick surfaces that are card-like boxes at least ~90 px wide laid out in rows (tiles, KPI cards, panels).
 *     Every visible match becomes a floor; matches are re-read every frame, so re-rendered content is fine.
 *  4. If the tool already has its own header buttons, add a small button there and pass  toggle: '#its-id'
 *     so the off switch sits with the tool's controls; otherwise a round toggle is added bottom-right.
 *  5. Leave his behaviour, art and timings exactly as they are — that is the point of sharing one file.
 *
 * ── OPTIONS (all optional except surfaces) ─────────────────────────────────────────────────────────────────────────
 *  surfaces    CSS selector of the floor elements                                    default '[data-goat-surface]'
 *  toggle      CSS selector or element of an existing button; false = no button      default: auto round button
 *  graveLine   selector of an element whose TOP edge the headstones stand on         default: 24 px below lowest floor
 *  graveGap    px below the lowest floor when no graveLine is given                  default 24
 *  size        goat width in px                                                      default 105
 *  cardMotion  false = floors don't tilt or sink under him                           default true
 *  zIndex      stacking level of the goat layer and toggle                           default 40
 *  startDelay  ms before he appears (lets entrance animations finish)                default 1300
 *  storageKey  localStorage key that remembers the on/off choice                     default 'percona-goat'
 *  API: PerconaGoat.init(opts) · PerconaGoat.start() · PerconaGoat.stop() · PerconaGoat.version
 *
 * ── WHAT HE DOES (the rules) ───────────────────────────────────────────────────────────────────────────────────────
 *  • Lives on the top edges of the floors. Walks with a cocky strut: chest out, chin up, high-stepping forelegs,
 *    a nod on every step; hooves stay planted (stride matched to speed). Each leg has hip, knee and hoof joints.
 *  • Idles: looks around, blinks, flicks his tail, grazes, paws the floor, strikes a proud pose.
 *  • Leaps to a neighbouring floor (same row mostly, sometimes up/down a row): crouches with knees flexed first,
 *    pushes off, tucks his forelegs, reaches to land, absorbs the landing, then a chin flick.
 *  • Floors feel his weight: the one he stands on sinks ~3 px and seesaws up to ~1° toward his side, gives a little
 *    on each step, dips at take-off and bounces on landing (uses the CSS `translate`/`rotate` properties on the
 *    floor elements; set cardMotion:false if a tool animates those properties itself).
 *  • Click him: a happy hop. Grab and drag him: he dangles from where he was grabbed and swings with the pointer,
 *    legs paddling, head thrashing, eyes popped wide. Let go: he falls straight down to the next floor below.
 *  • Dropped below the top of the lowest floor in his column: he falls off the bottom of the page, an RIP headstone
 *    on a mound of dirt rises on the grave line, and ~2 s later a fresh goat drops in from the top of the page onto
 *    a top-row floor. Headstones stay until the page is reloaded (never stored).
 *  • Polite by design: hidden when the visitor prefers reduced motion and in print; an on/off switch remembered in
 *    localStorage; never blocks clicks except on himself; page height never grows because of him.
 *  • Brand: the mascot is the Percona G.O.A.T. (a mountain goat). This art is cut from official brand photos —
 *    don't recolour, redraw or swap it.
 * ==================================================================================================================
 */
(function(){
'use strict';
var VERSION='1.0.0';
var RIG={"nf": {"fore": 1, "far": 0, "up": {"box": [417.0, 380.0, 80.0, 156.0], "piv": [458, 418.0], "src": "data:image/webp;base64,UklGRpgCAABXRUJQVlA4WAoAAAAQAAAAFwAALgAAQUxQSF8BAAABkINt2xk675ecU9tuN9u27dXtZNu2bXu2NXW23U52839vkf9Lps4RMQH8X/6S2t3U7qd2K61f59NRvt2W1os1aT2frKqpXOzHdD/trfHuyUuXSPlgWZlja49/pSbgjzPDSg7qt/JDEuXXjXUKVqi4JWJC5YNueTKyFjpITaLHCmcAVY78pF35Zm5BSEbDQ05t1Jsd8kLCipfobMpd5QIgbHIxot25WdkhyFJj9Xuq7WwbASDFhr81KT+OKyYCBCUG309wu1c2CJC1QJerJrrlxRGbtc4JOp/jk+pZJCaj/AFVX8TjEPwrUnjGL1p2IYhBiMl0lm0+wULbLss2RpatHkG2s3SWbYZcN2xjEMZAwkOMfMo2vgDrDcrn5RDEieyl80Q8mSESF2I0I8MyhPD1VPU49jcEqP2BGqP8VA2BR5D9Ol1MxAtZYAywlpFnDkJDiOUexwEJlsQpv7dE4AEAVlA4IBIBAAAQBwCdASoYAC8APkUaikOioaEarfwAKAREtIBoSMWu8yf67VAP1ARmvuFPvNMIQb3A/oNCtyJazjtnkM7V4HHUAAD+7Pv9Kck2OhlwonGLZErvmnvmDpXJkGY7UA/LDZspoR0LFyv4CemF2cryD6RDMrPH/cDwnQX3xYSxZrrT7sc1O5Fw39DJhFWqMsF73S/Gf/f/x2B5eylagMh4gQnk6/2vw3q+5Wxf8TkfVe0/h3HOZQLv7cuE7Pbp1bFBTTEQaLRPvPeQfSWGtAT0G49YNOEjTUs4Jt09GlvW7coeQMp68CTUW9hh54PuyfO+Z6pLetUV+4eof+sx/vHnhZikUeOe4kvKaqQ1feC+Py9maAAA"}, "lo": {"box": [417.0, 520.0, 80.0, 86.0], "piv": [449.0, 528.0], "src": "data:image/webp;base64,UklGRjQCAABXRUJQVlA4WAoAAAAQAAAAFwAAGQAAQUxQSOsAAAAJkJttt2pF31q4u7u7u4QUoBE5DVAHtVADEalGPu7uevYa2WvPlBARE4CG0cMaEwCT1wvXGoiaXBxj/B04uisB78e5A0c/FV8IxIUHpDumX+9hCUa+w73LJOGTd/FMU4zqGHzgH8v+W5X3BkmQkFuLxL6QKnQ0e5+SoLEatyZJaCwyifViCdApgb+FRk0xHSUuDA6ZJuTUeFbfjzhC0QckQqANX211B43BMObAUAj4A/lBYlnhwWO1mDLUgKvfa4pwxWpnRGMS9moyiRFy1g3/I4artr2WaUTISBQr2a80+QuE75mDZhO7pn8BAFZQOCAiAQAA0AUAnQEqGAAaAD5FHItDoqGhGAYAKAREsYBbCsXCmh/4PgK/0zFomisq12ocYCJMub5N/NcD6AD++IKrTyb/8NfCNyN55oAh4ThYMd9uvyzivMivbkN/e2EB5V71353+kmWjvqXamqrytgL2levRQRN66KIirq0TWzWGrR3Hrb63E/6PzulPG5eP+b/Rz6NF/uqA8+UqMtcb11mGPEdjF8nbhb9PkSoexiqL8jkfg4IH/jv/6xF/4Nbyui1poDaJXintffyHF/oUzdW14XXDe1Xcu5GK77gvXF5aAJAEx/d4rYZkV/YcnG6f/X94n38Q71/9v35Xo/XYP/J1sTZJFAgaN5+k9vlu+0+DXyr+u59f2KZYIoRhrvebA+v3//Fh4AA="}, "hf": {"box": [417.0, 594.0, 80.0, 50.0], "piv": [450.0, 600.0], "src": "data:image/webp;base64,UklGRrYBAABXRUJQVlA4WAoAAAAQAAAAFwAADgAAQUxQSLwAAAABkJtteypkb75zcCoudnBoXUpfgZ6LkpYFpHJ3rdwrhzlYwJ1f8uUtkpwZImICBJu0jCrvC8TATzFp/8SoHIRE1pjVubdqiCfondv+H6PlThrwa9XFqLYHSSBN2pxmsDzMNcYTNGkWx7cySKiVLgOVAybxjJReUDNYLkM8pBh1NoPyvMQYz6DuU12W4eIQJFnlP1VHOtX//7sgCCZoeCZJVfojMRiUtZ9cP5IPl9f3Q6kgLgDQ3N9XhkQQBFZQOCDUAAAAUAUAnQEqGAAPAD5JHI1DoqGhmAQAKASEs4ApgC3n5mv+V4AD9QB9sVk/J+nIypiv+ywAAP77+ZV94S4+llPtS91NG/j+AanNt9zty9qCH0UIM+VD9IhcW+DpqEUz+1KLtE16R3u/g1DeiOmz9FWv3hhWNUf/2v/4lQz0bXfps+aoT3mi+Bf/ev8THUw//jC97+ewW/a+asTSjo/2sL77n/1B9T4C/hrjN/9a896v05hv/rkPtAa3dL5LfxQEyaaGv88D5u5+95PYwCTqnohw7zSjgAA="}}, "ff": {"fore": 1, "far": 1, "up": {"box": [402.5, 374.0, 72.60000000000001, 158.4], "piv": [430, 415.8], "src": "data:image/webp;base64,UklGRjICAABXRUJQVlA4WAoAAAAQAAAAFQAALgAAQUxQSCMBAAABkLNtmylG78yJbdtOldq2bZS5UiVlsrul/4Ar2/sDdnvbtr1n5lsMTrllREwA/c+UHpH73gv56vpRD349O7au3e7Guf3rx8qtfmzumW8rSrWQ9LglKjTGYRaC7mb5+IHB6n4eOGB3NQnMi3sp4HaSnuV680p12+ZbNRwAuz8YEf3sVCwdM5NyUhG7/qc0cWm9wrf/EUmjsz4MAKu4ZCToSiI4gPwDRpKelyoC1/4kaSB/1sIB4Cx+MyFBPf9wTH42kfS9UlX/xETQ/VxwgKHwIgmdS+eDwf4JOWi2CxwAOFZNBM3BUTV9IakSdD8FXBV7gYTKpa1gUDKf3eSqBM3AUTlY0Qh6kA2uW9C4dJozphsiodkCB7oOkvIfQctGDS5p5jQAVlA4IOgAAAAQBwCdASoWAC8APkkei0SioYquAwAUAkJaQDRvXB3vgA8l25Xngi+hm8DR+jOiHzkjrUh14OSyWg2JsdYdejpOAAD+8aw6wFNw3mpqu+1yvLtBvEJcOwE7PbhvvdgLqmCYYbPtJSJy8eyYlrAu2+IoPhycuoDMZY7/iYVKiXvy5Bwbdzceaf+l8UlYeZe06NDylLMO63r9P+gTih7r07Iy5pkYYJZq0w/Sm78oQfzPaA90eabPPqJy5lQQou4kZGSXWJCSiYPZaWkX/oMcf9MtlCyW5e2+VxNMEVSjQuTh37x/xXdhAAAA"}, "lo": {"box": [402.5, 514.8, 72.60000000000001, 85.80000000000001], "piv": [435.5, 523.6], "src": "data:image/webp;base64,UklGRugBAABXRUJQVlA4WAoAAAAQAAAAFQAAGQAAQUxQSNYAAAAJgGPbdrLlvODuTulSuUNHpxVzof8X02II7nTu7pC84svLGCJiAsCF3JrPA1C5m990gaxwTzxwcIBi3iMROPxxCe+Ixs4Q7K9AVLgn9ftfIuCTEMzCpKoClZhLaiAQL0hqwk5R2gxNK+w0oNZy2j6AM5osYbZJxWjM8xJRpiQQVR58vmZcqBtEYpBfJGSFvl4r3y8s/OVloKPEG1AomC0kt1pvaT2EjPCIpmyIy4AnuUglFlQsp+uj/y5SKmpJaM3lIRBk99SpgQtzK8GBcvmWIlqwmh8AVlA4IOwAAABQBwCdASoWABoAPkEYikOioaEb/VQAKAQEtIAO0A8km2ADzAf4DluZmG+AfpKL/oOF0MU8Qd/KazZY7tSyxqQ2lY2AAP73xGJmA/4aD8E10RJoztxel2vYOKkFTdcSJ1VahuKFS4JfcLsWVib/NAwBkh8viQjgCD/AJFotmUO9ehLqAbppS9zt2TvV5ITqAiRwtMrnvTtv5zFvQADVPehNoC6iMVlLuogjuLUzbNv96TFD80vyvOYarlOO/v3Hb/zEAO81nGHSNTG7HiV6sw/eqky+pXX3nMEAV9ztEb9/n+T42MNh6dRuQAAAAA=="}, "hf": {"box": [402.5, 587.4, 72.60000000000001, 50.6], "piv": [436.6, 594.0], "src": "data:image/webp;base64,UklGRqQBAABXRUJQVlA4WAoAAAAQAAAAFQAADgAAQUxQSMUAAAABgJtt27Hn/hDb6P4jAySVUbm0uUeO7MDWdlJngBxprc628+L++c4QERPgollLhtT6tRgOABd9FKEouRVmWYBt5R5qFUor2Q47wHNAAyquOBbgYJCKhpKrrgWg/FxoE8WdWFiI6r+jseZZEiyEDXzu/hhIbtSlwwIqBnPOqUMITsFBoJ1+b6DVey0cADYyrwwo2A4XgIXsFylkgJbyl51BYEeMktRKK5Lc9lhWgIO81ZnNf5LXCytj6bBgWtfe3JUPABYAAABWUDgguAAAALAEAJ0BKhYADwA+SRyMQ6KhoRgEACgEhLOADtHfJVuQBUgA4vkd48rM5qN11AAA/v25qP7gXgzXw65Z9a2bEbZ+Zl1XmbBRfXXx99vSjP7W9lNTsW8q8ri3YXSJFhI/Lxonf/3//iYhl8+A5D/+XIirYDPROZi+d7EA7imwzPObuqLkN7B4o0F6oJL1n0vs08avqV3zBPZPKHETD14HZxFi3iQPA32ZhM+tEb/OBcf/piJKGVcvAAA="}}, "nh": {"fore": 0, "far": 0, "up": {"box": [100.61904761904759, 344.0, 126.0, 128.0], "piv": [170, 374.0], "src": "data:image/webp;base64,UklGRmoDAABXRUJQVlA4WAoAAAAQAAAAJQAAJQAAQUxQSI8BAAABkENr2yFJ3/dXjda2bdu2bdveyN7MdmTbG9q2bbP+7w1quv6/e5VGxATgv/i9jozdL956kTDkyNHPkZB/yJRjPyR8iQtUXfoUEjYnNvXgi58RdlKJ6i/bfc+TMDEnyVKi9ui99yDWRACXXOa4rC1PQlvzKyZi4uJ3rMm7l3e+gvyKOr0S2JXnB6d12/7Tx5RoxGWInbfb+pTL125vfMnr3oG2ITg/qGCalIXG+MilDp6IBcHHuWVSxsVmqudjyn8GGjb05Tax0Q5F5yUipoQLtMCi4MnGhsRETnIfl90PS/v6lPcxxdPgshXB24kVc/r8TM5sCGy+3DMgcwIKqbjwaztv1k+oFk2hHRoHD+biHWzeOK0TijnFCdEWvl4cmzmnotCKumiBseD6iFqJYgMwJdgAbSR4Oa1q7mgKqKjgTQt4t7BuwWQcbCo0TAVHKubKGkWBY9eYCS4PyecmdAIpd5YZ9KhMKYk4GPXSIsEEj2qSS4ZMLd7AQGNtGiazYlehg4mMIxspV0ECCZ60VWYAVlA4ILQBAABwCgCdASomACYAPkkgjUUioiERxnwoBISzgGB+x3so1219yNltqAfxj+Uf57gAP10JfKE2lbBycd4PJqrf7t77+A5DhAz6eo9NPb2H2V/w/+lExLbEYbT2ZyacAAD+/STLat0RxtUGNaFQPb7RoaznMRitpkTJe3AiI//blwKq2BftyEYtP/w15kyQlQBiVnLHlk5gdrCOdXVDjCF65t4QQDGXvcGo5GPvYDphqUFmmcMvfmnpcoBKked2nQ8mmRjAU+S9bg9tq6vIi0oT3Ryq/xCGPPI+T57y4pIv9R37T+NFrOJcqxv90Mzcl/yZ1pZ5wDjcjL+E+u+kFlpqWuBnKmmSndf+VgU1asQbz+NxlDvZQ7DC3wXlj0VoxbXFXpHrousI8cTx+dYCvrpxfzPN6gPS7DdCM/EKH9swFHqK/wKQAPyGFTiD/0saEGLmRciTeFJPD5bG9urf+huJ2tuMFXF8nb59teWijN7wGouuc1Z9mcNEJvUOGFne8jAqRdwvURCn5SjBVjG7O70ppT/SvrwJjndpmzIGjcEA69EQ0//UOeCM+bj4qVyqpq0MuCq+AAAA"}, "lo": {"box": [100.61904761904759, 456.0, 126.0, 138.0], "piv": [140.6190476190476, 464.0], "src": "data:image/webp;base64,UklGRoADAABXRUJQVlA4WAoAAAAQAAAAJQAAKAAAQUxQSIEBAAABkLNtm2m78t9vVmzbtq3WnW11KQ+q2J3tVClt25VtqzvnZGbe8JsvIibAufkM1EcWTa9cHokOk4sYU+72QZYiGPo2JXBjGUFaqzsMOvocpEHKLgxRFXlvsLNA//eMqri1LkxaXmFQRP7ML2PT8FRCnAAHAym9N6GwnwkEuYyqF00hJlnOT8b/BV4sZSTDf2g890NggmrXGDR74IxK7NbtNAKKLWPUbEFmIig7P1KzE86owvxC1V4joGTr2wyKQxAbQYNLqhMOYlTrmiLwfAkjSLHVqhvljUSKLVdEvm4OZwIUX8Wo+NLBSFB6k+rnALNy8zzjvxg5BJkJHAZ+UwSOsev1SuGZbyXo/JxBsQHOxqHvZ0bF8eJi1e6VIvBFTYhRmw+KyC8d4EwEdR4y/IchjEVmdUfjORfFTBwaPWTU7CslYtP9uybydXWYZJjDQGUsGAZns4xe43msZDELkb06Bj8EWZqg9B0GVeTjtnBJcC6fXkXP7cjSMoxN4c+QD6cCAFZQOCDYAQAAkAoAnQEqJgApAD5FHotDoqGhGqqtVCgERLKAYM8QBvFFY5/CXzKgHn+x5fXyp7AX8R/mv+s4BD9MzWHMUrmNb6l/1+DN6UT8/nch/na3YczZO4hEjJ+TjA3neFwAAP7zZVXO9cdBusl4fJljedMz5/9c7hLro4Pa6RX7Jl3afuLc8/4vUw5xIuLi8CcdBAOz5f66z8elxjbN7O3iOEDOpvAIqZBNI2aA8Jcjan/4Mb5/UIdyI3UB8E/6QJKj/+TYviSoQaL7nICb+kbWA9OZ7YX7Zu65cz6G3FnzX/p/xAGzesP+KwBYqSlscF+PZ2CYdN+h2kdIg4X/VX4XiJIoYG+8TGd46DdEzEEoIh7XIkgBluYuHr/mjex22C8QhlfJon0Ek533KDW8E7HS/Ev1hr4UzTG9QP1PzyGfr6Cl1ieKsVE9gPwM+HzRjt2clMTreTBp14o/P8aieeY1PwKbn1CycNtfBlFgvmHDvpNoLghF40moZqk27CCqqzhbFsAuVBZciFGCBRX7L1qlUbJ1rbGcXziwzfywPjVaTobzENGBSZqX9OnNU8uESDLlz3g6AWoLvQGRIdJDRDqBXuLqvEFyb980AtEIE6HL3+Zb+J39BnjzS4AAAA=="}, "hf": {"box": [100.61904761904759, 582.0, 126.0, 62.0], "piv": [151.6190476190476, 588.0], "src": "data:image/webp;base64,UklGRg4CAABXRUJQVlA4WAoAAAAQAAAAJQAAEgAAQUxQSPAAAAABgFtteyrk+xPc3aWjdCkZQDtalx1o3b1kCwbQihXcK3e9N/nQ3IwQERMAABK7zpCuhsMSg8iCxHUaJxrTgZhI0OhkaK0Td3IgHrrsh6Wz4XqhSLRB8vPQiQGboaMoqb7Ybq26ty7GzMWoKBCUpSFtjcaFJ6mQKBCIrn63dNpN8wDRqH+n254XKIzQREj1VH1vXSyPC8QHtFph6MDQDEH7UKi8M9bB8qAc4gFKVhk40ARNUH4aX/gZBJY0QWDIUT9QaH/lb0vSHq8mK/jVaJmfWLgMzN7UYn+GQDxBAUBFbX0JAIjAu46JiQGAmBgtcAZWUDgg+AAAALAFAJ0BKiYAEwA+SR6MRKKhoRVcBgAoBIS0gAHxNzUBlx2ZfqMw9IYgIwvi5GCPVFIYGv9mAAD+/bU2OlkJYcuG2tL8BBR+iCyFl24oZiqybvWw22vdAL9fjatHlCzDzTgP/s/DsGWQrVz5jGCkgRz9J6UZ6OtGU0qnmMcHlA1j+ajMS5o12DRrSYPtT4Xq79/6f/7e8NKYzy+sfSFK/hQdG5nr3lm4hoafTtQA78hhCLTCOJ8DvOTmi4YtlzxbabHCn4rhO/bD0hbwxuR+Qmfsh2AyObb9wUkwtoAJH9gzuBNICosJ9KuHon9EZx88j16THqp4AAAA"}}, "fh": {"fore": 0, "far": 1, "up": {"box": [94.0, 334.0, 96.0, 152.0], "piv": [150, 364.0], "src": "data:image/webp;base64,UklGRgoDAABXRUJQVlA4WAoAAAAQAAAAHAAALQAAQUxQSJcBAAABn+SgbSRJOqd7dvljfg5DROTP/5g8ySdG0DBMzHRK1K6u1rITqg5z3A7ribyaG66QMOPJKyEmTWC3/TMbIaL/aQXIjiRJkaysZbOT4sHX018ifssw0FDVnQ/2qns1iIgJWHz+8OWDoPeizCNeGFKyF9RY2K/kUivYS+qcCrov4gTpV3T5Cq63UiC9ZDekpOiuW4n9yK1O6F+zkS+wPAWwzxWWwtXQlfgO4qbrPnWYBUbNJj0WSYk62oSuwgiGMg3SpTwiIHmoiT3sYECNRVXYREwxAthoEkqTYJgSIGnIkWgmr2kP0HSYF22QIQcACCFaG5F//Vf1OOa2ckqXBAAMDwVb5DBb+W+zTIpGQu9j4n81jKUF4PEi+N8eQ5PY/nbAU2axBiL/Hid7greSQBeQ75PwyaKUDVqH+0A8ZV4tIS7Jv+4Z79aIxro/HdJ7iAo6iGl/m8yRM7zE8O1bhJPmAu5f9+YJLUkJL9cuAc3EszYXYAb3Qn0M05IeA+Q9SvgdKlyE+3ERupTZQZx/mrhWOovndF3wCQBWUDggTAEAANAIAJ0BKh0ALgA+SRyNRCKhoRgKrVQoBIS0gGZuCUWfiQd+bVnmVBP4v/S98dJiTGgnABGGkGCR8m/XNd8aTpQsNSi5cJ8CAKNOKDlZ4CAA/vEhgSYDidnRk11FWPPLf87v5T/8JrkF14KJNnYeOAIV/98sOhoOx/eBi2hFeA2qt7QcgUDtR916cejfeEJU+jsGLM7zZ/9XLtC/4V9lnWq87oH0NfJUrzXlM4iz1GUUraIxriuH+nu6hDLw0zrKl0dbvo2udY0jTIsEo4kCixyQ+kgxb0JMZGQefWsQuZtP6ZcePgzhfJomg0ZMHBXJ6uvjPVs5Ezvcfp4ltYW89EaYZ/xMNxePpCW3UKiXqlJD/8H3ZcL/eqFRVEHep/Jc8O4HuIT8hvHSvAdbiH3QJCngIT3UYZ4j+mnRwH8WwH5X5LuR/6wb8cgeQgAA"}, "lo": {"box": [94.0, 470.0, 96.0, 122.0], "piv": [142.0, 478.0], "src": "data:image/webp;base64,UklGRuwCAABXRUJQVlA4WAoAAAAQAAAAHAAAJAAAQUxQSFUBAAAJoKZt27GtOs4727atCbgp9K/RuKbRYGzbtt17n9W67+taQ4iICQCQZx3ZWQtd+/C+HwOCv78hutaXsz8q0R/vCJrnt3Do1+fvAbhzf6DQsF8f1DNnPxQHzLf3Q3Cn+Aoiql9fhxL0N+LihXvW1+c4BNffBHhzK2FuXMK9y2+V0PsTv0sLjtdCXNz4jhvl9wmy1qM9LevHJ5y697AFX7+Sr8PMf83Htzj1xWqI4SNRauj7dzL/HTmSrOrIFc9La8jQFNRrz2j//pmyvg1mWI0hw1KUn6vX0Br6P1Q+fpYbRTnhEfxXHjcHZWDKMAugMol01XT6C1Ni6PCQEzBqWmDxsJqa1Cssno4yo6bgBkxZQclMHEtbgxEbSY+djhqYTTgmFo53p7BgdFVEdeKuYvqTxhAWy9aiwPgRMRiMoi+mTkQRl7tHca+O3hxTXbjNpYPZPabqPwBWUDggcAEAADAJAJ0BKh0AJQA+SSCLRCKiIRVcBgAoBISzgFnaBaoA/ZXCADYYcmj5d9EffAP1gHbE3H7HTCs82fZVCmdpaxXsfl8CG8s5/aVMlfuFqR6+JgAA/uXZ9j/Qr/53vaxAqGNQAMOpjI4azPAWpH6e1UoSwqEYPDiV4tib6fOFMMXcqseSYVrmeL6eQxAjA6NLa9x6kMDN2mj8pRBv/8uUt6rbz/XYw2NM07n6j59ah4vxBUJl/w/0C0zmmPUwpkHtmWk1v4ljWRKVz0lVeLZuwbWtcfDoORaiuuBU2ytuMKnl5vMwIPWR6LpIlrVdGJD2ObfZDcaEo6uVStUr3cdbfbvhW5/4kH3NzSLpJn3j9FukMCihP/p6//3r5grL8XrubT19mXI4706Sznb4yDZBb9Y07y060rieRP5mB9k0sge54F+Dsf+LeoI3o0vIPDhTf1BQMu3lkpvJKX9Y5JUd15vEtfL3c/U0v/DX50D86xAA"}, "hf": {"box": [94.0, 580.0, 96.0, 58.0], "piv": [144.0, 586.0], "src": "data:image/webp;base64,UklGRo4BAABXRUJQVlA4WAoAAAAQAAAAHAAAEAAAQUxQSMkAAAABgGJrm4Ll/WZ+vElzmiZ3t84aqCTW4e4aqd69Qrbk7jbzfdh8hyVExATgt0HFrbD87eUsEwQlUdae+ICwqyGrMim7zCEng1AZFAtLmPkyG0ZV8O4U4mTRkoIo+15Ywf69HCYEQuUMc0icTJEGBl3iFV72k0Ehg9pL4RDLaVkUIUiI6bjSHSVAFdd+wrpEDcimdYrTHCepYND67FhxkKCDtUv+w3vvvPf+874NRmWwLtqrfJAKJr9nrq6lfmxnY3N3oQz/HbE2CkEAVlA4IJ4AAABQBACdASodABEAPkUYikOioaEb/VQAKAREtIAAMINBwYmjzSj+fw2rZ7yAAP78rFSX15v/GCnygX+L2Xxth9z9bgj8/Z8zQcHGLR8SZ0FZ/rRf3z/ySM/sHHjznjBzRMfdR107UuizBUGdOPprLSlrezan/xcO0RNPzp1Eivn8P91p//2GIuYV/YYCd7piNJnc6yc2tWDBYyD1esAAAA=="}}, "body": {"box": [75, 40, 498, 435], "src": "data:image/webp;base64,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"}, "head": {"box": [414, 25, 272, 418], "piv": [514, 290], "src": "data:image/webp;base64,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"}, "tail": {"box": [85, 227, 37, 41], "piv": [112, 258], "src": "data:image/webp;base64,UklGRjABAABXRUJQVlA4WAoAAAAQAAAACgAACwAAQUxQSHsAAAABcFtr25q8H8FdSpcaWkqXUldgAIchMgB0NgALWMUKDj2lV/EE2CEiJsDhw//kqJ8w/gps5VOT6Mu1kORrDjoADCsL8joOAlC5y6I0doIA50QWpU/LQERInWVRvjVARMyQE3l5lwYIwaUsS2/WCRAqm3mnHDMBIIvfCgAAVlA4II4AAADwAgCdASoLAAwAAQAaJQBOhglfkgEXAbwAUTTv2+t5gADVrPrgf/UJ4Fv9y6zkwc8gK/KfR7I60tRsz45zCZph+ynT2Tt/1Q//8YHc2RCuVZwqfqH6DIvB+i//lXJn9kKrfxgBX3/lKTBcOujOk8AIrJW373e8WvPj8N8Ipxxlf/qs1/Aw2g8isuXLNSAA"}, "lid": {"box": [583, 216, 28, 22], "piv": [597, 218], "src": "data:image/webp;base64,UklGRpwAAABXRUJQVlA4WAoAAAAQAAAABwAABgAAQUxQSDEAAAABUFTbpkUXEWRRQQN1ZXjT7xnpEBEK27ZBCuM9omKZJirR0CG+eI/lxYZNzTDH400BAFZQOCBEAAAA0AEAnQEqCAAHAAEAGiWkAA+AEG/e3oAA/vuhQvarVRtc7VL4OsozIx6Hbw9+PfzVPUwaJ8J8+mn5My+efz8QGdoAAAA="}, "W": 700, "H": 644};
var CSS="#percona-goat-layer{position:absolute;left:0;top:0;width:0;height:0;z-index:__Z__}\n#percona-goat{position:absolute;left:0;top:0;z-index:2;pointer-events:none;will-change:transform;opacity:0;transition:opacity .4s ease}\n#percona-goat.on{opacity:1}\n#percona-goat .pg-dir{position:absolute;inset:0;transform-origin:44% 50%;transition:transform .26s cubic-bezier(.45,0,.3,1.2)}\n#percona-goat.face-l .pg-dir{transform:scaleX(-1)}\n#percona-goat .pg-body{position:absolute;inset:0;transform-origin:44% 100%;filter:drop-shadow(0 4px 3px rgba(0,0,0,.25))}\n#percona-goat .pg-rig{position:absolute;left:0;top:0;transform-origin:0 0}\n#percona-goat .pg-torso{position:absolute;inset:0;transform-origin:52% 80%}\n#percona-goat .pg-p{position:absolute}\n#percona-goat .pg-rig img{display:block;width:100%;height:100%;user-select:none;-webkit-user-drag:none}\n#percona-goat .pg-hit{position:absolute;left:14%;right:4%;top:22%;bottom:2%;pointer-events:auto;cursor:grab;touch-action:none;background:none;border:0;padding:0}\n#percona-goat .pg-drop{position:absolute;inset:0}\n#percona-goat.carry,#percona-goat.fall,#percona-goat.held{z-index:3}\n#percona-goat.carry .pg-hit{cursor:grabbing}\nhtml.pgoat-carrying [data-goat-floor]{pointer-events:none}\n#percona-goat.thru{overflow:hidden}\n.pg-grave svg{display:block}\n.pg-grave{position:absolute;left:0;top:0;width:88px;height:80px;z-index:1;pointer-events:none;filter:drop-shadow(0 3px 3px rgba(0,0,0,.3))}\n.pg-grave .pgs-mound{transform-box:fill-box;transform-origin:50% 100%;animation:pgs-mound .35s cubic-bezier(.3,1.5,.6,1) both}\n.pg-grave .pgs-stone{transform-box:fill-box;transform-origin:50% 100%;animation:pgs-rise .7s .25s cubic-bezier(.3,1.45,.55,1) both}\n@keyframes pgs-mound{0%{transform:scale(.2,0)}100%{transform:none}}\n@keyframes pgs-rise{0%{transform:translateY(18px) scaleY(.15);opacity:0}55%{opacity:1}100%{transform:none;opacity:1}}\n@media print{.pg-grave{display:none}}\n#percona-goat .pg-eyes{position:absolute;width:100px;height:100px;transform:scale(0);transform-origin:50% 54%;transition:transform .16s ease-in;pointer-events:none}\n#percona-goat .pg-eye{position:absolute;left:0;top:0;width:100px;height:100px}\n#percona-goat .pg-eye.far{transform:scale(.86)}\n#percona-goat.held .pg-eyes,#percona-goat.fall .pg-eyes{transition:transform .22s cubic-bezier(.34,1.9,.5,1)}\n#percona-goat.held .pg-shadow,#percona-goat.fall .pg-shadow{opacity:0}\n#percona-goat .pg-shadow{position:absolute;left:14%;right:26%;bottom:-3px;height:7px;border-radius:50%;background:rgba(0,0,0,.36);filter:blur(2px);transition:opacity .2s ease,transform .2s ease}\n#percona-goat.air .pg-shadow,#percona-goat.happy .pg-shadow{opacity:.35;transform:scale(.6)}\n#percona-goat.idle .pg-body{animation:pg-breathe 3.2s ease-in-out infinite}\n#percona-goat.crouch .pg-body{transform:scale(1.02,.97);transition:transform .24s cubic-bezier(.3,0,.4,1)}\n#percona-goat.air .pg-body{transform:scale(.99,1.02);transition:transform .16s ease}\n#percona-goat.land .pg-body{animation:pg-land .4s cubic-bezier(.3,1.4,.6,1)}\n@keyframes pg-breathe{0%,100%{transform:scale(1,1)}50%{transform:scale(1.006,.994)}}\n@keyframes pg-land{0%{transform:scale(1.04,.95)}100%{transform:none}}\n\n#percona-goat-toggle{position:fixed;right:16px;bottom:16px;z-index:__Z__;width:40px;height:40px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;\n  border:1px solid rgba(255,255,255,.22);background:rgba(18,17,17,.72);color:#fff;backdrop-filter:blur(6px);box-shadow:0 6px 18px -8px rgba(0,0,0,.6);transition:opacity .2s ease,transform .3s cubic-bezier(.34,1.56,.64,1)}\n#percona-goat-toggle:hover{transform:translateY(-1px) rotate(-8deg)}\n#percona-goat-toggle:focus-visible{outline:2px solid #8f6bff;outline-offset:2px}\n#percona-goat-toggle[aria-pressed=false]{opacity:.5}\n#percona-goat-toggle svg{width:20px;height:20px}\n@media (prefers-reduced-motion:reduce){#percona-goat,#percona-goat-toggle,.pg-grave{display:none}}\n@media print{#percona-goat,#percona-goat-toggle,.pg-grave{display:none}}";
var ICON="<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M8 9C6 6 5.5 3.5 7 2M16 9c2-3 2.5-5.5 1-7\"/><path d=\"M5 10.5l3-.5M19 10.5l-3-.5\"/><path d=\"M8 9h8l-.6 6.2c-.2 2-1.7 3.8-3.4 3.8s-3.2-1.8-3.4-3.8L8 9Z\"/><path d=\"M10.5 19.2c.4 1.6 1 2.8 1.5 2.8s1.1-1.2 1.5-2.8\"/><circle cx=\"10.4\" cy=\"12.2\" r=\".6\" fill=\"currentColor\"/><circle cx=\"13.6\" cy=\"12.2\" r=\".6\" fill=\"currentColor\"/></svg>";
function injectCss(z){ if(document.getElementById('percona-goat-css')) return; var s=document.createElement('style'); s.id='percona-goat-css'; s.textContent=CSS.split('__Z__').join(String(z)); document.head.appendChild(s); }
function makeToggle(){ var b=document.getElementById('percona-goat-toggle'); if(b) return b; b=document.createElement('button'); b.id='percona-goat-toggle'; b.type='button'; b.innerHTML=ICON; document.body.appendChild(b); return b; }
/* ==== the G.O.A.T.: side-view puppet built from the official Percona goat photos (3 joints a leg). Walks the tile tops and leaps between them ==== */
function init(opts){
  opts=opts||{}; if(window.PerconaGoat&&window.PerconaGoat.running) return window.PerconaGoat;
  var SURF=opts.surfaces||'[data-goat-surface]', R=RIG, K=(opts.size||105)/R.W, RM=matchMedia('(prefers-reduced-motion: reduce)'), KEY=opts.storageKey||'percona-goat', on=true;
  injectCss(opts.zIndex||40);
  var grid=document.createElement('div'); grid.id='percona-goat-layer'; grid.setAttribute('aria-hidden','true'); document.body.appendChild(grid);   // zero-size origin; everything is placed relative to it
  var btn=opts.toggle===false?null:(typeof opts.toggle==='string'?document.querySelector(opts.toggle):(opts.toggle&&opts.toggle.nodeType?opts.toggle:makeToggle()));
  try{ on=localStorage.getItem(KEY)!=='off'; }catch(e){}
  var W=Math.round(R.W*K), H=Math.round(R.H*K), FOOT=0;
  var g=document.createElement('div'); g.id='percona-goat'; g.setAttribute('aria-hidden','true'); g.style.width=W+'px'; g.style.height=H+'px';
  g.innerHTML='<div class="pg-drop"><div class="pg-dir"><div class="pg-shadow"></div><div class="pg-body"><div class="pg-rig"><div class="pg-torso"></div></div></div></div></div><button class="pg-hit" type="button" tabindex="-1" aria-hidden="true"></button>';
  grid.appendChild(g);
  var rig=g.querySelector('.pg-rig'), torsoEl=g.querySelector('.pg-torso'); rig.style.width=R.W+'px'; rig.style.height=R.H+'px'; rig.style.transform='scale('+K+')';
  function part(p,parent,ox,oy){ var d=document.createElement('div'); d.className='pg-p';
    d.style.cssText='left:'+(p.box[0]-ox).toFixed(1)+'px;top:'+(p.box[1]-oy).toFixed(1)+'px;width:'+p.box[2].toFixed(1)+'px;height:'+p.box[3].toFixed(1)+'px;transform-origin:'+(p.piv?(p.piv[0]-p.box[0]).toFixed(1)+'px '+(p.piv[1]-p.box[1]).toFixed(1)+'px':'0 0');
    var i=new Image(); i.alt=''; i.draggable=false; i.src=p.src; d.appendChild(i); parent.appendChild(d); return {el:d}; }
  var SIGN=-1;   // the art faces right; the gait below is written facing left, so every joint angle is mirrored
  function rot(j,a){ j.el.style.transform='rotate('+(SIGN*a).toFixed(2)+'deg)'; }
  var LEG={}, ORDER=['nh','nf','fh','ff'], DRAW=['ff','fh','nh','nf'], OFF={nh:0,nf:.25,fh:.5,ff:.75};   // lateral-sequence walk
  DRAW.forEach(function(k){ var L=R[k], u=part(L.up,torsoEl,0,0), l=part(L.lo,u.el,L.up.box[0],L.up.box[1]), h=part(L.hf,l.el,L.lo.box[0],L.lo.box[1]);
    LEG[k]={u:u,l:l,h:h,fore:!!L.fore}; });
  var tail=part(R.tail,torsoEl,0,0), bodyP=part(R.body,torsoEl,0,0), head=part(R.head,torsoEl,0,0), lid=part(R.lid,head.el,R.head.box[0],R.head.box[1]);
  /* panic eyes: cartoon-big, pinprick pupils, popped open over the real eye while he is grabbed and falling */
  var EX=R.lid.piv[0]-R.head.box[0], EY=R.lid.piv[1]+9-R.head.box[1];
  function eyeSvg(){ return '<svg viewBox="-50 -50 100 100" width="100" height="100"><defs><radialGradient id="pgScl" cx="42%" cy="38%" r="62%"><stop offset="0" stop-color="#fbf7f0"/><stop offset=".75" stop-color="#ece5da"/><stop offset="1" stop-color="#cdc3b5"/></radialGradient></defs>'
    +'<ellipse cx="0" cy="0" rx="30" ry="32" fill="url(#pgScl)" stroke="#5b4b3e" stroke-width="2.2"/>'
    +'<g class="pg-pupil"><circle r="13.5" fill="#c58a2b"/><circle r="13.5" fill="none" stroke="#7a5418" stroke-width="1.6"/><rect x="-6" y="-2.4" width="12" height="4.8" rx="2.4" fill="#120e0b"/><circle cx="-4.5" cy="-5" r="2.6" fill="#fff" opacity=".9"/></g>'
    +'<path d="M-27 -12 C-18 -30 18 -30 27 -12" fill="none" stroke="#3d322a" stroke-width="2.4" stroke-linecap="round" opacity=".55"/></svg>'; }
  var eyes=document.createElement('div'); eyes.className='pg-eyes';
  eyes.style.cssText='left:'+(EX-50)+'px;top:'+(EY-52)+'px';
  eyes.innerHTML='<div class="pg-eye near">'+eyeSvg()+'</div>';
  head.el.appendChild(eyes); var pupils=eyes.querySelectorAll('.pg-pupil'), pupilAt=0;
  var torso={el:torsoEl};
  /* ---- motion state ---- */
  var st={tile:0,x:0,face:-1,mode:'idle',until:0,tx:0,jump:null}, raf=0, last=0;
  var an={phase:0,walk:0,crouch:0,air:-1,land:0,happy:-1,look:0,lookT:0,lookAt:0,nV:0,nA:0,hV:0,hA:0,bA:0,bV:0,nib:0,stomp:0,swing:0,swingV:0,shake:0,proud:0,proudT:0,blink:-1,blinkAt:0,earA:0,earV:0,earAt:0,wag:0,wagAt:0};
  var tcache=null;   // the floors: every visible element matching the surfaces selector, re-read each frame so re-rendered pages just work
  var tiles=function(){ if(tcache) return tcache; tcache=Array.prototype.filter.call(document.querySelectorAll(SURF),function(c){ if(g.contains(c)) return false; var r=c.getBoundingClientRect(); return r.width>=90&&r.height>=24&&getComputedStyle(c).visibility!=='hidden'; });
    tcache.forEach(function(c){ c.setAttribute('data-goat-floor',''); }); return tcache; };
  /* ---- the cards feel his weight: each card carries a little spring (sink and seesaw tilt), and every surface query
         reads the card's top edge where his hooves actually are ---- */
  var CS=[]; function cs(i){ return CS[i]||(CS[i]={a:0,av:0,y:0,yv:0,set:false}); }
  function top(i){ var gr=grid.getBoundingClientRect(), el=tiles()[i], r=el.getBoundingClientRect(), a=cs(i).a*Math.PI/180, w=el.offsetWidth||r.width,
      cx=(r.left+r.right)/2-gr.left, yc=r.top-gr.top+(w/2)*Math.abs(Math.sin(a)), k=Math.tan(a);
    return {l:r.left-gr.left, r:r.right-gr.left, y:yc, cx:cx, w:w, at:function(x){ return yc+(x-cx)*k; }}; }
  var GROUNDED={walk:1,toedge:1,idle:1,crouch:1,landed:1,happy:1};
  function kick(i,dy,da){ if(i==null||i<0) return; var c=cs(i); c.yv+=dy; c.av+=da||0; }
  function cardFx(dt){ var T=tiles();
    for(var i=0;i<T.length;i++){ var c=cs(i), aT=0, yT=0;
      if(i===st.tile&&GROUNDED[st.mode]){ var gr=grid.getBoundingClientRect(), r=T[i].getBoundingClientRect(), cx=(r.left+r.right)/2-gr.left, half=(T[i].offsetWidth||r.width)/2;
        aT=0.9*Math.max(-1,Math.min(1,(st.x-cx)/half));                                                  // seesaws toward the side he stands on
        yT=2.6+1.8*an.crouch+0.7*an.walk*Math.pow(Math.abs(Math.sin(2*Math.PI*an.phase)),4); }          // sinks under him, a little give on each step
      c.av+=((aT-c.a)*70-c.av*8)*dt; c.a+=c.av*dt; c.yv+=((yT-c.y)*150-c.yv*11)*dt; c.y+=c.yv*dt;
      var still=Math.abs(c.a)<.004&&Math.abs(c.y)<.02&&Math.abs(c.av)<.01&&Math.abs(c.yv)<.05;
      if(still&&aT===0&&yT===0){ c.a=c.av=c.y=c.yv=0; if(c.set){ T[i].style.translate=''; T[i].style.rotate=''; c.set=false; } continue; }
      T[i].style.translate='0 '+c.y.toFixed(2)+'px'; T[i].style.rotate=c.a.toFixed(3)+'deg'; c.set=true; } }
  function cardsReset(){ tiles().forEach(function(el,i){ var c=cs(i); c.a=c.av=c.y=c.yv=0; c.set=false; el.style.translate=''; el.style.rotate=''; }); }
  function set(cls){ g.classList.remove('walk','idle','crouch','air','land','happy','held','fall'); if(cls) g.classList.add(cls); }
  function face(f){ st.face=f; g.classList.toggle('face-l',f<0); }
  var FX=.44;   // footprint centre as a share of the box width
  function place(x,y){ g.style.transform='translate('+(x-W*FX).toFixed(1)+'px,'+(y-H+FOOT).toFixed(1)+'px)'; }
  function rnd(a,b){ return a+Math.random()*(b-a); }
  function ss(e0,e1,x){ var t=Math.max(0,Math.min(1,(x-e0)/(e1-e0))); return t*t*(3-2*t); }
  function mix(a,b,t){ return a+(b-a)*t; }
  function approach(v,t,rate,dt){ return v+(t-v)*(1-Math.exp(-rate*dt)); }
  function spring(o,kA,kV,target,k,d,dt){ o[kV]+=((target-o[kA])*k-o[kV]*d)*dt; o[kA]+=o[kV]*dt; return o[kA]; }
  /* ---- the animator ---- */
  var STRIDE=32, drop=g.querySelector('.pg-drop'), hit=g.querySelector('.pg-hit'), drag=null;   // screen px per gait cycle, matched to leg sweep so hooves stay planted
  function pose(dt,now){
    an.walk=approach(an.walk,(st.mode==='walk'||st.mode==='toedge')?1:0,9,dt);
    an.crouch=approach(an.crouch,st.mode==='crouch'?1:0,st.mode==='crouch'?20:14,dt);
    an.land=Math.max(0,an.land-dt/0.36); an.stomp=Math.max(0,an.stomp-dt); an.proudT=Math.max(0,an.proudT-dt);
    an.proud=approach(an.proud,an.proudT>0?1:0,5,dt);
    var w=an.walk, c=Math.max(an.crouch, an.land*an.land), air=an.happy>=0?an.happy:an.air, ph=an.phase;
    ORDER.forEach(function(k){ var L=LEG[k], fore=L.fore, A=fore?19:15.5, up=0, lo=0, hf=0;
      var p=(ph+OFF[k])%1, duty=.62;
      if(p<duty){ var s=p/duty; up=A*(1-2*s); lo=fore? -5*Math.sin(Math.PI*s) : 4*Math.sin(Math.PI*s); hf=-(up+lo); }          // stance: hoof stays flat on the ground
      else { var s2=(p-duty)/(1-duty), e=s2*s2*(3-2*s2), lift=Math.sin(Math.PI*Math.pow(s2,.75));
        up=-A+2*A*e+(fore?9*Math.pow(Math.sin(Math.PI*s2),2)*s2:0);          // forelegs kick out before they plant: the strut
        if(fore){ lo=-80*lift; hf=-34*lift+(-(up+lo))*(1-lift); }                                                             // knee folds, hoof flicks back
        else    { lo= 42*lift; hf=-30*lift+(-(up+lo))*(1-lift); } }                                                            // hock folds, hoof tucks
      up*=w; lo*=w; hf*=w;
      if(k==='nf'&&an.stomp>0){ var tS=1-an.stomp/0.9, sl=Math.pow(Math.abs(Math.sin(2*Math.PI*tS)),.8); up+=12*sl; lo+=-72*sl; hf+=-18*sl; }   // paws the tile twice
      if(fore){ up+=27*c; lo+=-54*c; hf+=27*c; } else { up+=-24*c; lo+=48*c; hf+=-24*c; }      // anticipation: knees flex like springs, hooves stay planted
      if(air>=0){ var t=air, out=ss(0,.18,t), mid=ss(.25,.55,t), rch=ss(.55,.85,t);
        if(fore){ up=mix(mix(0,42,out),26,rch); lo=mix(mix(0,-104,out),-10,rch); hf=mix(mix(0,-34,out),4,rch); }
        else    { up=mix(mix(mix(0,-42,out),2,mid),-6,rch); lo=mix(mix(mix(0,-6,out),58,mid),14,rch); hf=mix(mix(mix(0,-26,out),-40,mid),-4,rch); } }
      rot(L.u,up); rot(L.l,lo); rot(L.h,hf); });
    // torso: rises over the planted legs, a slight roll with the weight shift, sinks into the crouch, pitches in flight
    var bob=-9*w*Math.pow(Math.abs(Math.cos(2*Math.PI*ph)),1.6)+16*c, roll=1.8*w*Math.sin(2*Math.PI*ph)+1.6*w+2.6*an.proud;   // chest out, a rolling swagger
    if(air>=0) roll=mix(mix(0,-7.5,ss(0,.2,air)),6,ss(.45,.95,air));
    torso.el.style.transform='translateY('+bob.toFixed(2)+'px) rotate('+(SIGN*roll).toFixed(2)+'deg)';
    // head: nods with the gait, looks about, lowers to browse; a spring gives it weight
    if(st.mode==='idle'&&now>an.lookAt){ an.lookT=[-5,-2,0,0,4,6][Math.floor(Math.random()*6)]; an.lookAt=now+rnd(1200,3200); }
    var hT=(st.mode==='idle'?an.lookT*.7:0)+4*w+3.6*w*Math.sin(4*Math.PI*ph+1)-5*c+7*an.proud+(st.mode==='idle'?3:0);   // chin up, a nod on every step
    if(an.nib>0){ an.nib-=dt; hT=-9+1.2*Math.sin(now/90); }
    if(an.stomp>0) hT=-3;
    if(air>=0) hT=mix(5,-4,ss(.15,.9,air));
    head.el.style.transform='rotate('+(SIGN*spring(an,'hA','hV',hT,150,15,dt)).toFixed(2)+'deg) scale(1.07)';   // a slightly larger head: halfway to the illustrated goat
    // blink, and a tail that flicks while walking and now and then when standing
    if(now>an.blinkAt&&an.blink<0){ an.blink=0; an.blinkAt=now+rnd(2400,5600); }
    var lidS=0; if(an.blink>=0){ an.blink+=dt/0.17; lidS=Math.sin(Math.PI*Math.min(1,an.blink)); if(an.blink>=1) an.blink=-1; }
    lid.el.style.transform='scaleY('+lidS.toFixed(3)+')';
    if(st.mode==='idle'&&now>an.wagAt){ an.wag=.6; an.wagAt=now+rnd(3500,8000); }
    an.wag=Math.max(0,an.wag-dt);
    if(st.mode==='held'||(st.mode==='fall'&&!st.calm)){ var tt=now/1000, held=st.mode==='held', fq=held?6.5:4.2, amp=held?1:.75;
      ORDER.forEach(function(k,i){ var L=LEG[k], ph2=2*Math.PI*fq*tt+i*1.9, u2, l2, h2;
        if(L.fore){ u2=amp*(14+30*Math.sin(ph2)); l2=-amp*(46+36*Math.sin(ph2+1.1)); h2=-amp*(18+16*Math.sin(ph2+2)); }
        else      { u2=-amp*(10+26*Math.sin(ph2)); l2=amp*(30+30*Math.sin(ph2+1.1)); h2=-amp*(16+16*Math.sin(ph2+2)); }
        rot(L.u,u2); rot(L.l,l2); rot(L.h,h2); });
      head.el.style.transform='rotate('+(SIGN*(10+(held?9:5)*Math.sin(2*Math.PI*(held?4.6:3)*tt))).toFixed(2)+'deg) scale(1.07)';
      torso.el.style.transform='translateY(0) rotate('+(SIGN*(held?3*Math.sin(2*Math.PI*2.3*tt):-4)).toFixed(2)+'deg)';
      lid.el.style.transform='scaleY(0)';
      if(now>pupilAt){ pupilAt=now+rnd(130,260); var jx=rnd(-5,8), jy=rnd(-8,3); pupils.forEach(function(pp,i){ pp.setAttribute('transform','translate('+(jx+(i?2:0)).toFixed(1)+' '+(jy+(i?1:0)).toFixed(1)+')'); }); }
      eyes.style.transform='scale('+(held?.9+.03*Math.sin(now/60):.8).toFixed(3)+')';
      rot(tail,-26+10*Math.sin(2*Math.PI*7*tt)); return; }
    eyes.style.transform='';
    if(an.shake>0){ an.shake-=dt; head.el.style.transform='rotate('+(SIGN*(4+8*Math.sin(now/32)*Math.min(1,an.shake/.25))).toFixed(2)+'deg) scale(1.07)'; }
    rot(tail,(air>=0?-18:0)-10*an.proud-4*w+w*7*Math.sin(8*Math.PI*ph)+(an.wag>0?12*Math.sin(now/45)*an.wag/.6:0));
  }
  function neighbours(i){ var T=tiles(), me=top(i), out=[]; T.forEach(function(c,j){ if(j===i) return; var o=top(j);
      var sameRow=Math.abs(o.y-me.y)<8, adjCol=Math.abs(((o.l+o.r)/2)-((me.l+me.r)/2))<(me.r-me.l)*1.2;
      var nextRow=Math.abs(o.y-me.y)<(me.r-me.l)*1.1 && Math.abs((o.l+o.r)/2-(me.l+me.r)/2)<(me.r-me.l)*.6;
      if(sameRow&&adjCol) out.push({j:j,w:3}); else if(nextRow) out.push({j:j,w:1}); }); return out; }
  function decide(now){
    var p=top(st.tile), r=Math.random();
    if(r<.4){ st.mode='walk'; st.tx=rnd(p.l+36,p.r-36); face(st.tx>st.x?1:-1); set('walk'); }
    else if(r<.62){ st.mode='idle'; st.until=now+rnd(1800,3800); set('idle'); var q2=Math.random();
      if(q2<.3){ an.proudT=rnd(2,3.2); an.wag=.6; }           // strikes a pose: chest out, chin up
      else if(q2<.52) an.stomp=.9;                             // paws the tile
      else if(q2<.75) an.nib=rnd(1.2,2.2);
      else face(-st.face); }
    else { var n=neighbours(st.tile); if(!n.length){ st.mode='idle'; st.until=now+1500; set('idle'); return; }
      var pool=[]; n.forEach(function(o){ for(var k=0;k<o.w;k++) pool.push(o.j); }); var j=pool[Math.floor(Math.random()*pool.length)], qq=top(j);
      var edge = qq.l>p.r-2 ? p.r-22 : qq.r<p.l+2 ? p.l+22 : Math.max(p.l+36,Math.min(p.r-36,(qq.l+qq.r)/2+rnd(-60,60)));
      st.mode='toedge'; st.tx=edge; st.next=j; face(st.tx>st.x?1:-1); set('walk'); }
  }
  function leap(now){
    var p=top(st.tile), qq=top(st.next), land = qq.l>p.r-2 ? qq.l+rnd(28,74) : qq.r<p.l+2 ? qq.r-rnd(28,74) : Math.max(qq.l+36,Math.min(qq.r-36,st.x+rnd(-40,40)));
    var dy=qq.y-p.y, dist=Math.hypot(land-st.x,dy), h=Math.max(48, Math.min(150, (dy<0?-dy:0)+52+dist*.12));
    face(land>st.x?1:land<st.x?-1:st.face);
    set('crouch'); st.mode='crouch'; st.until=now+280; st.jump={x0:st.x,x1:land,from:st.tile,to:st.next,h:h,t0:now+280,d:Math.max(560,Math.min(920,400+dist*.9))};
  }
  /* ---- grab, drag, drop: the goat panics while carried, then falls to the next card top below him;
         below the last card he drops off the bottom of the page and falls back in from the top ---- */
  function cards(){ return tiles().map(function(c,j){ var t=top(j); t.j=j; return t; }); }
  function docBottom(){ var gr=grid.getBoundingClientRect(), hb=document.documentElement.getBoundingClientRect().bottom;   // in-flow page bottom: the goat and graves never stretch it
    return Math.max(hb, scrollY>0?hb:innerHeight)-gr.top; }
  function pageTop(){ var gr=grid.getBoundingClientRect(); return -(gr.top+scrollY); }
  function columnFor(x){ var C=cards(), inside=C.filter(function(c){ return x>=c.l+20&&x<=c.r-20; });
    if(inside.length) return inside;
    var best=null, bd=1e9; C.forEach(function(c){ var d=Math.abs((c.l+c.r)/2-x); if(d<bd){ bd=d; best=c; } });
    return C.filter(function(c){ return Math.abs((c.l+c.r)/2-(best.l+best.r)/2)<4; }); }
  function swingTo(target,dt){ an.swingV+=((target-an.swing)*90-an.swingV*7)*dt; an.swing+=an.swingV*dt; }
  function fallStep(dt,now){
    var prevY=st.y; st.vy=Math.min(1800,st.vy+2600*dt); st.y+=st.vy*dt; st.x+=st.vx*dt; st.vx*=Math.pow(.15,dt);
    var col=columnFor(st.x), c0=col[0]; st.x+= (Math.max(c0.l+34,Math.min(c0.r-34,st.x))-st.x)*Math.min(1,dt*5);     // drift into the column of cards he is over
    var below=col.filter(function(c){ return c.at(st.x)>=prevY-1; }).sort(function(a,b){ return a.at(st.x)-b.at(st.x); })[0];
    swingTo(0,dt); drop.style.transform='rotate('+an.swing.toFixed(2)+'deg)';
    if(below&&st.y>=below.at(st.x)){ st.y=below.at(st.x); st.tile=below.j; kick(below.j,Math.min(320,120+st.vy*.12),24*Math.max(-1,Math.min(1,(st.x-below.cx)/(below.w/2)))); g.classList.remove('thru'); drop.style.transform=''; an.swing=0; an.swingV=0;
      st.mode='landed'; st.until=now+900; set('land'); an.land=1; an.shake=st.calm?0:.55; an.proudT=2.2; an.hV+=120; an.air=-1; st.calm=false; return; }   // thud, shake it off, act like it was the plan
    var bot=docBottom();
    g.classList.toggle('thru',!below&&st.y>bot-12);
    if(!below&&st.y>bot){ var ex=st.y-bot; g.classList.add('thru'); place(st.x,bot); drop.style.transform='translateY('+ex.toFixed(1)+'px) rotate('+an.swing.toFixed(2)+'deg)';
      if(ex>H+4){ g.classList.remove('thru'); drop.style.transform=''; bury(st.x); st.mode='gone'; set(''); g.style.visibility='hidden'; g.style.display='none'; st.until=now+2200; }
      return; }
    place(st.x,st.y);
  }
  /* ---- off the bottom of the page: a little headstone marks the spot (kept until the page is reloaded), then a new goat drops in ---- */
  var STONE='<svg viewBox="0 0 64 58" width="88" height="80" aria-hidden="true"><defs>'
    +'<linearGradient id="pgStone" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c9c6c0"/><stop offset=".55" stop-color="#a19d96"/><stop offset="1" stop-color="#7a7670"/></linearGradient>'
    +'<radialGradient id="pgDirt" cx="50%" cy="30%" r="70%"><stop offset="0" stop-color="#7a5636"/><stop offset="1" stop-color="#4a3220"/></radialGradient></defs>'
    +'<g class="pgs-stone"><path d="M16 52V22C16 11 23 5 32 5S48 11 48 22V52Z" fill="url(#pgStone)" stroke="#67635d" stroke-width="1.4"/>'
    +'<path d="M19 50V22C19 13 25 8 32 8" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.6" stroke-linecap="round"/>'
    +'<text x="32" y="31" text-anchor="middle" font-family="Georgia,serif" font-weight="700" font-size="11.5" fill="#4d4a45" letter-spacing=".6">RIP</text>'
    +'<path d="M24 37h16M26 41h12" stroke="#7b7770" stroke-width="1.2" stroke-linecap="round" opacity=".8"/>'
    +'<path d="M44 16l-3 5l2 3" fill="none" stroke="#6d6963" stroke-width=".9"/></g>'
    +'<g class="pgs-mound"><ellipse cx="32" cy="52.5" rx="29" ry="6.5" fill="url(#pgDirt)"/>'
    +'<circle cx="12" cy="51" r="1.2" fill="#3b281a"/><circle cx="50" cy="53" r="1.1" fill="#3b281a"/><circle cx="40" cy="50" r=".9" fill="#8e6a48"/><circle cx="22" cy="54" r="1" fill="#8e6a48"/>'
    +'<path d="M51 50c-1-4 0-7 2-9M53 50c0-3 2-5 4-6" stroke="#6f9b4a" stroke-width="1.3" fill="none" stroke-linecap="round"/><circle cx="57.5" cy="43.5" r="1.8" fill="#f2d25c"/></g></svg>';
  var stones=[];
  function graveLine(){ var gr=grid.getBoundingClientRect(), f=opts.graveLine&&document.querySelector(opts.graveLine);   // a rule just below the lowest cards
    if(f) return f.getBoundingClientRect().top-gr.top; var c=cards(); return Math.min(docBottom()-2, Math.max.apply(null,c.map(function(q){ var r=tiles()[q.j].getBoundingClientRect(); return r.bottom-gr.top; }))+(opts.graveGap==null?24:opts.graveGap)); }
  function placeStone(s){ s.el.style.transform='translate('+(s.x-44).toFixed(1)+'px,'+(graveLine()-75).toFixed(1)+'px)'; }
  function bury(x){ var c=cards(), minX=Math.min.apply(null,c.map(function(q){return q.l;}))+46, maxX=Math.max.apply(null,c.map(function(q){return q.r;}))-46;
    x=Math.max(minX,Math.min(maxX,x)); for(var k=0;k<12&&stones.some(function(s){ return Math.abs(s.x-x)<94; });k++) x+= (k%2?-1:1)*94*(k+1);
    x=Math.max(minX,Math.min(maxX,x));
    var el=document.createElement('div'); el.className='pg-grave'; el.setAttribute('aria-hidden','true'); el.innerHTML=STONE; grid.appendChild(el);
    var s={el:el,x:x}; stones.push(s); placeStone(s); }
  function respawn(now){ var c=cards(), topRow=c.filter(function(q){ return q.y<=Math.min.apply(null,c.map(function(z){return z.y;}))+2; }), t=topRow[Math.floor(Math.random()*topRow.length)];
    st.x=rnd(t.l+50,t.r-50); st.y=pageTop()-2; st.vy=0; st.vx=0; st.calm=true; an.air=.82; an.swing=0; an.swingV=0; face(Math.random()<.5?1:-1);
    g.style.display=''; g.style.visibility=''; st.mode='fall'; set('fall'); place(st.x,st.y); }
  addEventListener('resize',function(){ stones.forEach(placeStone); });
  function grab(e){ if(e.button>0||!raf||st.mode==='gone') return; e.preventDefault(); try{ hit.setPointerCapture(e.pointerId); }catch(_){}
    var gr=grid.getBoundingClientRect(), b=g.getBoundingClientRect(), fy=(st.mode==='fall'||st.mode==='held')?st.y:(st.mode==='air'?b.bottom-gr.top:top(st.tile).y);
    drag={id:e.pointerId,sx:e.clientX,sy:e.clientY,moved:false,ox:(e.clientX-gr.left)-st.x,oy:(e.clientY-gr.top)-fy,lt:performance.now(),vx:0,vy:0,
          gx:e.clientX-b.left,gy:e.clientY-b.top}; st.y=fy; }
  function move(e){ if(!drag||e.pointerId!==drag.id) return;
    if(!drag.moved){ if(Math.hypot(e.clientX-drag.sx,e.clientY-drag.sy)<5) return; drag.moved=true; st.mode='held'; set('held'); g.classList.add('carry'); document.documentElement.classList.add('pgoat-carrying'); an.air=-1; an.happy=-1; an.crouch=0; an.land=0;
      drop.style.transformOrigin=drag.gx.toFixed(1)+'px '+drag.gy.toFixed(1)+'px'; }
    var gr=grid.getBoundingClientRect(), nx=e.clientX-gr.left-drag.ox, ny=e.clientY-gr.top-drag.oy, now=performance.now(), d=Math.max(8,now-drag.lt)/1000;
    drag.vx=drag.vx*.6+((nx-st.x)/d)*.4; drag.vy=drag.vy*.6+((ny-st.y)/d)*.4; drag.lt=now; st.x=nx; st.y=ny; place(st.x,st.y); }
  function release(e){ if(!drag||e.pointerId!==drag.id) return; var d=drag; drag=null; g.classList.remove('carry'); document.documentElement.classList.remove('pgoat-carrying');
    if(!d.moved){ if(st.mode!=='air'&&st.mode!=='crouch'&&st.mode!=='happy'&&st.mode!=='fall'){ st.mode='happy'; st.t0=performance.now(); set('happy'); } return; }   // a plain click still makes him hop
    st.calm=false; an.air=-1; st.mode='fall'; set('fall'); st.vy=Math.max(-500,Math.min(500,d.vy*.35)); st.vx=Math.max(-400,Math.min(400,d.vx*.3)); }
  hit.addEventListener('pointerdown',grab); hit.addEventListener('pointermove',move); hit.addEventListener('pointerup',release); hit.addEventListener('pointercancel',release);
  function frame(now){
    raf=requestAnimationFrame(frame); if(!on||document.hidden){ last=0; return; }
    var dt=Math.min(.05,(now-(last||now))/1000); last=now; tcache=null;
    if(!tiles().length) return; if(!tiles()[st.tile]) st.tile=0;
    if(opts.cardMotion!==false) cardFx(dt);
    if(st.mode==='held'){ var vx=drag?drag.vx:0; if(drag) drag.vx*=Math.pow(.02,dt);
      swingTo(Math.max(-38,Math.min(38,vx*.03))+4*Math.sin(now/120),dt); drop.style.transform='rotate('+an.swing.toFixed(2)+'deg)'; pose(dt,now); return; }   // dangles and swings from where he was grabbed
    if(st.mode==='fall'){ fallStep(dt,now); pose(dt,now); return; }
    if(st.mode==='gone'){ if(now>st.until) respawn(now); return; }
    var p=top(st.tile);
    if(st.mode==='walk'||st.mode==='toedge'){ var v=30, dx=st.tx-st.x, s=Math.sign(dx)*Math.min(Math.abs(dx),v*dt*Math.max(.2,an.walk)); st.x+=s; an.phase=(an.phase+Math.abs(s)/STRIDE)%1; place(st.x,p.at(st.x));
      if(Math.abs(st.tx-st.x)<.5){ if(st.mode==='toedge') leap(now); else { st.mode='idle'; st.until=now+rnd(900,2400); set('idle'); } } }
    else if(st.mode==='idle'){ place(st.x,p.at(st.x)); if(now>st.until) decide(now); }
    else if(st.mode==='crouch'){ place(st.x,p.at(st.x)); if(now>=st.until){ st.mode='air'; set('air'); an.crouch=0; kick(st.tile,80,0); } }
    else if(st.mode==='air'){ var Jp=st.jump, t=Math.min(1,(now-Jp.t0)/Jp.d), a=top(Jp.from), b=top(Jp.to);
      var x=Jp.x0+(Jp.x1-Jp.x0)*t, ya=a.at(Jp.x0), yb=b.at(Jp.x1), y=ya+(yb-ya)*t-4*Jp.h*t*(1-t); place(x,y); an.air=t;
      if(t>=1){ st.tile=Jp.to; st.x=Jp.x1; kick(Jp.to,150,14*Math.max(-1,Math.min(1,(Jp.x1-b.cx)/(b.w/2)))); st.mode='landed'; st.until=now+420; set('land'); an.air=-1; an.land=1; an.hV+=170; an.proudT=1.2; /* stuck the landing: chin flick */ } }
    else if(st.mode==='landed'){ place(st.x,p.at(st.x)); if(now>st.until){ st.mode='idle'; st.until=now+rnd(500,1500); set('idle'); } }
    else if(st.mode==='happy'){ var hp=(now-st.t0)/760; an.crouch=hp<.16?1:an.crouch; an.happy=hp<.16?-1:Math.min(1,(hp-.16)/.84);
      var hy=hp<.16?0:-32*Math.sin(Math.PI*Math.min(1,(hp-.16)/.84)); place(st.x,p.at(st.x)+hy);
      if(hp>=.16&&!st.hopped){ st.hopped=1; kick(st.tile,50,0); }
      if(hp>=1){ st.hopped=0; kick(st.tile,110,0); an.happy=-1; an.land=.9; st.mode='idle'; st.until=now+900; set('idle'); } }
    pose(dt,now);
  }
  function start(){ if(RM.matches||!on||raf) return; tcache=null; var T=tiles(); if(!T.length) return; st.tile=Math.floor(Math.random()*Math.min(3,T.length)); var p=top(st.tile); st.x=rnd(p.l+40,p.r-40); face(Math.random()<.5?1:-1);
    place(st.x,p.at(st.x)); st.mode='idle'; st.until=performance.now()+900; set('idle'); g.classList.add('on'); last=0; raf=requestAnimationFrame(frame); }
  function stop(){ g.classList.remove('on'); if(raf) cancelAnimationFrame(raf); raf=0; if(opts.cardMotion!==false) cardsReset(); }
  hit.addEventListener('click',function(e){ e.preventDefault(); e.stopPropagation(); });
  function syncBtn(){ if(!btn) return; btn.setAttribute('aria-pressed',String(on)); var l=on?'Hide the goat':'Show the goat'; btn.setAttribute('aria-label',l); btn.title=l; }
  if(btn) btn.addEventListener('click',function(){ on=!on; try{ localStorage.setItem(KEY,on?'on':'off'); }catch(e){} syncBtn(); on?start():stop(); });
  syncBtn(); addEventListener('resize',function(){ if(raf&&st.mode!=='held'&&st.mode!=='fall'){ var p=top(st.tile); st.x=Math.max(p.l+36,Math.min(p.r-36,st.x)); } });
  RM.addEventListener&&RM.addEventListener('change',function(){ RM.matches?stop():start(); });
  setTimeout(start, opts.startDelay==null?1300:opts.startDelay);   // let the page's own entrance animations finish
  var api={running:true,state:st,anim:an,start:function(){ on=true; syncBtn(); start(); },stop:function(){ on=false; syncBtn(); stop(); },cards:cards,stones:stones,version:VERSION};
  window.PerconaGoat=Object.assign(window.PerconaGoat||{},api); return window.PerconaGoat;
}

window.PerconaGoat=window.PerconaGoat||{}; window.PerconaGoat.init=init; window.PerconaGoat.version=VERSION;
// auto-start when the script tag carries data-surfaces="…" (or the page set window.PERCONA_GOAT={…} before this script)
var me=document.currentScript, auto=window.PERCONA_GOAT||(me&&me.dataset&&me.dataset.surfaces?{surfaces:me.dataset.surfaces,graveLine:me.dataset.graveLine,toggle:me.dataset.toggle==='false'?false:me.dataset.toggle,size:me.dataset.size?+me.dataset.size:undefined}:null);
if(auto){ var go=function(){ init(auto); }; if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',go); else go(); }
})();
