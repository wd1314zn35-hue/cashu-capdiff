# Cashu CapDiff

Compare two saved Cashu mint information responses and see which wallet amounts cross a published minting or melting limit. A smaller maximum can break a top-up flow while a disabled melt route affects withdrawals. CapDiff shows the two operations separately and gives concrete amounts in the original unit.

## Try the offline demo

Requires Python 3.8+ with its standard library. From the repository root, run:

```sh
python capdiff.py examples/before.json examples/after.json --probe bolt11:sat:100
```

The two files describe a fictional mint. In its second snapshot, a 1 sat BOLT11 mint falls below the new minimum; a 50,001 sat mint exceeds the new maximum. The 100 sat example stays within the published mint limits. The same 100 sat amount on the melt side changes to `disabled`. The demo exits with status 1 because the advertisement changed.

To examine your own snapshots, save two public `GET /v1/info` responses from the same mint at different times. Pass their local filenames in chronological order:

```sh
python capdiff.py earlier.json later.json --format json --probe bolt11:sat:21 --probe bolt12:msat:1000
```

The CLI opens local files only. It takes no wallet seed, ecash tokens, invoices, private keys or network credentials. Repeated probes are evaluated separately for minting and melting. Amounts are integers in the exact unit named in the method row. For example, sat and msat are separate rows; the comparator performs no conversions.

## Reading a report

| Output | Meaning |
| --- | --- |
| `within_limits` | The operation advertises `disabled: false`, lists the pair, and the amount lies between two published inclusive bounds. Actual quote acceptance also depends on method-specific settings and runtime conditions. |
| `below_min`, `above_max` | A published boundary excludes this amount. A single known bound is enough to establish exclusion. |
| `disabled` | The mint explicitly disabled the whole operation. The original method list and limits remain visible in the route description. |
| `not_advertised` | The method list was present and omitted this pair. An empty list explicitly advertises no pairs. |
| `unknown` or `?` | A required piece of evidence is missing. For example, a missing or null upper bound supplies no numeric ceiling. |

Each operation reports changes to its disabled flag and the availability of its method list. Routes show both advertisements and one boundary witness for each distinct change in amount status, plus every requested probe. Set `--format json` for structured output. `source` identifies user-requested amounts and automatically identified boundary examples. `route_changed` covers the advertised pair and limits, while a global disabled flag can change the outcome of a probe even if the route itself is unchanged.

A missing `nuts`, NUT section, or method list leaves the corresponding list unknown. Missing `disabled` does not imply that operations are enabled. Explicit null on a numeric bound and an omitted bound both mean that no numeric limit was published. Malformed JSON, ambiguous duplicate rows/keys, a negative limit, and inverted limits fail validation. A known difference between the two mint pubkeys is an input error; when a pubkey is missing, the report marks identity unverified. Two missing lists can therefore yield exit 0 with unknown coverage.

| Exit | Meaning |
| --- | --- |
| 0 | No change to tracked advertisements. |
| 1 | At least one tracked value or availability of information changed. |
| 2 | Invalid arguments, unreadable files, malformed policy, or a mint identity mismatch. |

The tool ignores timestamps, the human-readable mint name, unrelated NUTs and method-specific options. It compares the metadata supplied in the snapshots. This keeps checks focused on enablement, the advertised method/unit pairs, and their numeric limits.

## Verification

```sh
python -B -m unittest -v
```

The tests exercise both CLI formats and exit codes, automatic boundary witnesses, explicit probes, missing vs empty lists, inclusive bounds, omitted/null limits, invalid input, duplicate pairs and pubkey mismatches.

A read-only smoke test on November 26, 2026 fetched one information response from the public Mutinynet signet mint (`Nutshell/0.21.0`) and compared the file with itself. The CLI returned 0 with matching pubkeys. Each operation listed a single method and the 100 sat probe was `unknown` for both. This checks compatibility with a live response; the bundled fixtures demonstrate an actual policy change. [Mutinynet test environment](https://faucet.mutinynet.com/) · [Public information endpoint](https://cashu.mutinynet.com/v1/info)

## Protocol references

The field mappings follow the Cashu specifications at commit `8f83a974`. [NUT-06 Mint information](https://github.com/cashubtc/nuts/blob/8f83a974503643d47fef12614039dca0e17e8ab1/06.md) · [NUT-04 Mint settings](https://github.com/cashubtc/nuts/blob/8f83a974503643d47fef12614039dca0e17e8ab1/04.md#settings) · [NUT-05 Melt settings](https://github.com/cashubtc/nuts/blob/8f83a974503643d47fef12614039dca0e17e8ab1/05.md#settings)

MIT licensed. Built for Nut November 2026.
