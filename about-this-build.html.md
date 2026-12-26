# About this build

This documentation was built on **2026-12-26 00:27 UTC** from commit f07c83e on branch master, for **aix 0.0.94** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.94) is behind the latest release on PyPI (0.0.95): `pip install aix` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | f07c83edb96c0093cbe91022834c7e92d73cd646 |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 51870558360                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | f07c83edb96c0093cbe91022834c7e92d73cd646 (in the history of the built commit) |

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

Latest release: 0.0.95, newer than the documented version (0.0.94).

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout f07c83edb96c0093cbe91022834c7e92d73cd646
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
