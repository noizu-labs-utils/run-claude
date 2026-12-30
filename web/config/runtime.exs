import Config

# Runtime overrides for `mix release` containers. Only evaluated by the
# release's config provider — dev/test keep the settings in config.exs.
if config_env() == :prod do
  # Hologram 0.13 reads SECRET_KEY_BASE from the process environment at request
  # time in prod (endpoint config alone no longer suffices there). When the env
  # var is unset or empty, publish the endpoint's configured secret instead.
  unless System.get_env("SECRET_KEY_BASE") in [nil, ""] do
    secret = (Application.get_env(:run_claude_web, RunClaudeWeb.Endpoint) || [])[:secret_key_base]
    if is_binary(secret) and secret != "", do: System.put_env("SECRET_KEY_BASE", secret)
  end

  ip =
    System.get_env("BIND_IP", "0.0.0.0")
    |> String.split(".")
    |> Enum.map(&String.to_integer/1)
    |> List.to_tuple()

  port = System.get_env("PORT", "8150") |> String.to_integer()

  config :run_claude_web, RunClaudeWeb.Endpoint,
    url: [host: System.get_env("PHX_HOST", "run-claude.therobotlives.com")],
    http: [ip: ip, port: port],
    server: true
end
