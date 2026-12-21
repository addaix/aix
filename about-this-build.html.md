# About this build

This documentation was built on **2026-12-21 20:39 UTC** from commit 265f683 on branch master, for **aix 0.0.89** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.89) is behind the latest release on PyPI (0.0.90): `pip install aix` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 265f6836ee4d3ac271da655e9e6710292ae95dea |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 50893595967                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 265f6836ee4d3ac271da655e9e6710292ae95dea (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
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

Latest release: 0.0.90, newer than the documented version (0.0.89).

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout 265f6836ee4d3ac271da655e9e6710292ae95dea
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
