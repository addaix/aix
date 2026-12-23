# About this build

This documentation was built on **2026-12-23 17:48 UTC** from commit 5f894d1 on branch master, for **aix 0.0.90** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 5f894d19ca9863da832d246f4193220b367889bd |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 51397593530                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 5f894d19ca9863da832d246f4193220b367889bd (in the history of the built commit) |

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

Latest release: 0.0.90, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout 5f894d19ca9863da832d246f4193220b367889bd
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
