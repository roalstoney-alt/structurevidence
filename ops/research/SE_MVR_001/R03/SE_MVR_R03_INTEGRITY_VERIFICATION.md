# SE-MVR-001 R03 integrity verification

The baseline has 49 response bodies, split into 24 original acquisition bodies and 25 historical Ethereum bodies. The two append-only R03 captures add 48 and 54 bodies. The package preserves the original correction and all 12 Ethereum retrospective supply values. The three unverified synchronized cutoffs remain gaps.

- The owner archive includes exact source manifests, body SHA-256, explicit restrictions, a graph-to-record check and a package SHA-256 inventory.
- The two R03 acquisitions each captured the upstream Sky LitePSM Solidity source and its license. Those four receipt files are bundled in their original bytes with the accompanying AGPL license from the [upstream repository](https://github.com/sky-ecosystem/dss-lite-psm). The source is a standalone provenance specimen and is outside the website tree.
- Other raw bodies remain in the authorized local capture store. The inventory lists each exclusion. Authenticating a restricted response by its exact hash requires authorized access to its original bytes. A new API response cannot reconstruct those bytes.
- A reviewer can verify pinned contract results independently via the included semantic replay and request inputs. Compare Ethereum chain ID, fixed block identity, time and selected contract values. JSON response formatting is allowed to differ. This establishes mathematical equivalence for those calls.
- The complete receipt contains the actual access result for every endpoint, including transport, HTTP and prerequisite failures.

From the extracted package root, run `python3 -B verify_se_mvr_r03.py` for offline verification. Add `--local-root` with the authorized capture directory to check every original body if the files are available. Add `--recheck-chain` for the independent read-only Ethereum replay. These checks attest bytes and bindings. Provider claims remain scoped by the source report.

Execution receipt. All 151 authorized local raw bodies matched their expected SHA-256. Eighteen pinned Ethereum chain, block and read-call values matched on an independent public relay. The owner archive can verify the four bundled raw files directly.
