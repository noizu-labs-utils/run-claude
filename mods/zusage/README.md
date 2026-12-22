# zusage

A Claude Code plugin that adds the `/zusage` slash command: it opens a pane showing your z.ai quota at a glance — the 5-hour rolling token window, the weekly token window, MCP and web-search credit balances, and each window's reset time. Usage bars are colored by pressure (green → amber → red) so you can see at a glance when you're about to hit a cap.

## Requirements

- The `zai-quota` utility on your `PATH`, or at `/Users/keithbrings/Work/Space/Noizu/Projects/github-tools/bin/zai-quota`.
- A z.ai subscription key exposed as one of the environment variables `ZAI_SUB_KEY`, `ZAI_API_KEY`, or `ZAI_DEFAULT_API_KEY`.

## Loading the plugin

Symlink this folder into your `CLAUDE_CODE_PLUGIN_DIRS` directory (`~/.claude/live-mods`):

```sh
ln -sfn /path/to/mods/zusage ~/.claude/live-mods/zusage
```

or load it directly for one session:

```sh
claude --plugin-dir /path/to/mods/zusage
```
