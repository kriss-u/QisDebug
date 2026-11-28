# Public API

The 1.0 rewrite is in progress. Recording and assertions are implemented:
`start`, `end`, `recording`, `assert_state`, `assert_distribution`,
`assert_equivalent`, `load_run`, and the `Config`, `Run` and `Finding`
models. The CLI, the MCP server and the pytest plugin are thin readers over
`qisdebug.core.query`, documented under the reference pages. The full 1.0 API
is specified in the
"Interfaces fixed by this plan" section of
`docs/designs/qisdebug_1_0_design.md`. This page is generated from the
package's `__all__`, so it grows as the stages land.

## `qisdebug`

```{eval-rst}
.. automodule:: qisdebug
   :members:
   :show-inheritance:
```
