# YQL Workbench

The target role requires YQL and query optimization on large volumes. This repository demonstrates the transferable part without claiming access to internal infrastructure.

## What is real

- query text follows public YQL/YTsaurus/Yandex Query syntax patterns;
- `GROUP BY`, `OVER`, `PARTITION BY`, named `WINDOW` and `SessionWindow` examples are included;
- examples use early filtering and narrow projection before aggregation;
- static lint flags patterns that deserve review on large tables.

## What is not simulated

The project does **not** invent:

- bytes scanned;
- cluster execution time;
- YT operation graph;
- real join distribution strategy;
- real `EXPLAIN` output.

Those values depend on table schema, sorting, chunk layout, cluster settings and real platform statistics.

## Public references

- `https://ytsaurus.tech/docs/en/yql/`
- `https://ytsaurus.tech/docs/en/yql/syntax/group_by`
- `https://ytsaurus.tech/docs/en/yql/syntax/window`
- `https://ytsaurus.tech/docs/en/yql/syntax/pragma/yt`
- `https://yandex.cloud/en/docs/query/yql-tutorials/`
