# About this build

This documentation was built on **2026-12-27 12:55 UTC** from commit 06cc456 on branch master, for **aix 0.0.96** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.96) is behind the latest release on PyPI (0.0.97): `pip install aix` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 06cc45620adc76733e0eb2f0eb4e568f50f333ed |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 52111458171                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 06cc45620adc76733e0eb2f0eb4e568f50f333ed (in the history of the built commit) |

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

Latest release: 0.0.97, newer than the documented version (0.0.96).

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout 06cc45620adc76733e0eb2f0eb4e568f50f333ed
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
