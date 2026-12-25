# About this build

This documentation was built on **2026-12-25 20:25 UTC** from commit 67aa898 on branch master, for **aix 0.0.94** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 67aa898de8516d491198b7e1c468809c147273ba |
| Branch              | master                                   |
| Tags at this commit | 0.0.94                                   |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/aix            |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/aix                                                                    |
| Run          | 51842922425                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | ceb5b153423dc6822e782935d7a4e0392d9522d8 (in the history of the built commit) |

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

Latest release: 0.0.94, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/aix && cd aix
git checkout 67aa898de8516d491198b7e1c468809c147273ba
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
