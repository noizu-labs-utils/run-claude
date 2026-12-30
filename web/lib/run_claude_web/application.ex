defmodule RunClaudeWeb.Application do
  use Application

  @impl true
  def start(_type, _args) do
    # Hologram 0.13 reads SECRET_KEY_BASE from the process environment at
    # request time; publish the endpoint's configured secret when the env var
    # is unset/empty. Done at start because the app env is loaded by then —
    # during runtime.exs evaluation the application environment is not yet
    # applied, so config reads there return nil.
    publish_secret_key_base()

    children = [
      {Phoenix.PubSub, name: RunClaudeWeb.PubSub},
      RunClaudeWeb.Endpoint
    ]

    opts = [strategy: :one_for_one, name: RunClaudeWeb.Supervisor]
    Supervisor.start_link(children, opts)
  end

  @doc "Publishes the endpoint's configured secret to the process env when SECRET_KEY_BASE is unset or empty."
  def publish_secret_key_base do
    env = System.get_env("SECRET_KEY_BASE")

    if is_nil(env) or String.trim(env) == "" do
      secret = (Application.get_env(:run_claude_web, RunClaudeWeb.Endpoint) || [])[:secret_key_base]
      if is_binary(secret) and String.trim(secret) != "", do: System.put_env("SECRET_KEY_BASE", secret)
    end
  end
end
