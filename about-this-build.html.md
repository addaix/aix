# About this build

This documentation was built on **2026-12-26 01:03 UTC** from commit 16a9631 on branch master, for **aix 0.0.95** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.95) is behind the latest release on PyPI (0.0.96): `pip install aix` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 16a96316b0829f387e59b7affc90545bee7d6e7f |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 51874561586                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 16a96316b0829f387e59b7affc90545bee7d6e7f (in the history of the built commit) |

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

Latest release: 0.0.96, newer than the documented version (0.0.95).

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout 16a96316b0829f387e59b7affc90545bee7d6e7f
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
