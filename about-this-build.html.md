# About this build

This documentation was built on **2026-12-20 15:10 UTC** from commit bb6c2a2 on branch master, for **aix 0.0.87** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.87) is behind the latest release on PyPI (0.0.88): `pip install aix` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | bb6c2a20faa8d965355900d4292134af1d8a8e36 |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 50641659358                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | bb6c2a20faa8d965355900d4292134af1d8a8e36 (in the history of the built commit) |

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

Latest release: 0.0.88, newer than the documented version (0.0.87).

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout bb6c2a20faa8d965355900d4292134af1d8a8e36
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
