# Claude Code project instructions (`v14.0.1`)

@AGENTS.md

## Claude-specific guidance

- Keep common safety, two-model acceptance, and `v14.0.0` historical-record governance rules in `AGENTS.md`.
- Follow the matching source-verified skill only for the request at hand; editing a skill never proves execution or live rollout.
- Read target files and tests before editing, run offline checks with `python -B` and `-p no:cacheprovider` (`0` `.pyc`/`__pycache__`), and never infer Production state from development artifacts.
- Repository instructions do not grant access to other worktrees.
