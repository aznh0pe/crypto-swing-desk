# Live task prompts set by the check-in on 3 Dec 2026 (00:33 to 00:59 UTC)

The daily check-in built its own split of the strategy book (engine/bigdoc.py) in parallel with the owner's chat session and updated three task prompts for it before it found the other work. That split was dropped, never pushed and never published. The three prompts stayed on the tasks:

- `learning.md`: the nightly review (trig_01VmbbGRffU136QgLadHyxzB)
- `research.md`: the research run (trig_011jXmxrN4w8GuMN76dQEpu2)
- `weekly.md`: the recalibration (trig_01HJEqLNJWYVW7kUmx2oaHpw)

They describe parts in two slots that do not exist. Their steps still work with the published engine, which keeps the strategy book and backtest report whole: every write in writes.json is sent in order and pinned to the exported version. They are replaced by `ops/generated/` when the owner approves roadmap item 0 (a). Scan, maintenance and monthly prompts were not touched.
