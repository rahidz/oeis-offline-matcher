# Exact affine lookup

```bash
oeis affine-index
oeis affine '11,48,48,85,122,196,307,492,788,1269,2046,3304,5339,8632,13960,22581,36530,59100,95619,154708,250316'
```

This retrieves Fibonacci (A000045) as `37*A000045.terms[k] + 11`, with no bounds on
the scale or intercept; the last five terms independently verify the match.
To search a sequence beginning with a negative number,
put the options first, then `-- '-11,-48,...'`.

The index stores 5-, 8-, and 16-term signatures at catalog positions 0–5
and compact 5-term signatures at positions 6–24. A signature divides
differences from the first term by their signed GCD, making it invariant under
any nonzero rational scale and translation. Lookup uses the longest available
signature in each range, solves the coefficients as exact fractions, and
rejects any candidate that fails to match **every** input term.
For a leading plateau, lookup can move the signature window forward within
the indexed range and reports its zero-based `signature_start` in the query.
Terms outside the signature window are reported as holdout; they did not
select the candidate. In an expression, `k=0` is the first input term and `.terms[k+shift]`
indexes the sequence's stored term list. Neither is an absolute OEIS index;
`analyze --index-origin` does not change that alignment.
This branch requires concrete integer terms and skips constant signatures.

Build once to enable the branch in normal `oeis analyze`; a full catalog
rebuild or scheduled refresh preserves the opt-in. An older index still supports
positions 0–5; run `oeis affine-index` to extend it. Direct edits to stored terms
invalidate the signatures until the index is rebuilt.
