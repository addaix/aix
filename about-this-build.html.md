# About this build

This documentation was built on **2026-12-25 20:18 UTC** from commit 0ec7032 on branch master, for **aix 0.0.92** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.92) is behind the latest release on PyPI (0.0.93): `pip install aix` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 0ec7032aac882706b96b3c1bcfd23e9ae9d46e92 |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 51842212775                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 0ec7032aac882706b96b3c1bcfd23e9ae9d46e92 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #2b559f                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.93, newer than the documented version (0.0.92).

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout 0ec7032aac882706b96b3c1bcfd23e9ae9d46e92
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
